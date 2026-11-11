import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (
    Attempt, Choice, Course, Exam, ExamBlueprintRule, Question, Topic,
)
from .services import finalize_attempt, generate_paper


class ExamFlowTests(TestCase):
    def setUp(self):
        User = get_user_model()
        lecturer = User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.student = User.objects.create_user(username="stu", password="pass12345", role="STUDENT")
        self.other = User.objects.create_user(username="oth", password="pass12345", role="STUDENT")
        self.course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=lecturer)
        self.course.students.add(self.student, self.other)
        topic = Topic.objects.create(course=self.course, name="General")

        def make(qtype, text, marks, options=(), accepted=()):
            q = Question.objects.create(
                course=self.course, topic=topic, question_type=qtype, text=text,
                marks=marks, accepted_answers=list(accepted),
            )
            for opt_text, ok in options:
                Choice.objects.create(question=q, text=opt_text, is_correct=ok)
            return q

        make("MCQ", "Pick B", 1, [("A", False), ("B", True), ("C", False)])
        make("MULTI", "Pick A and C", 2, [("A", True), ("B", False), ("C", True), ("D", False)])
        make("TF", "True is true", 1, [("True", True), ("False", False)])
        make("SHORT", "Spell it", 2, accepted=["Normalization", "Normalisation"])

        now = timezone.now()
        self.exam = Exam.objects.create(
            course=self.course, title="Flow exam", duration_minutes=30,
            start_time=now - timedelta(hours=1), end_time=now + timedelta(hours=1),
            is_published=True,
        )
        ExamBlueprintRule.objects.create(exam=self.exam, topic=topic, num_questions=4)

    def start(self):
        self.client.login(username="stu", password="pass12345")
        self.client.post(reverse("start_exam", args=[self.exam.id]))
        return Attempt.objects.get(exam=self.exam, student=self.student)

    def correct_form_data(self, attempt):
        data = {}
        for item in attempt.items.select_related("question"):
            q = item.question
            key = f"q_{q.id}"
            if q.question_type == "SHORT":
                data[key] = "  normalisation "
            else:
                data[key] = [str(c.id) for c in q.choices.filter(is_correct=True)]
        return data

    def test_dashboard_lists_exam_for_enrolled_student(self):
        self.client.login(username="stu", password="pass12345")
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "Flow exam")

    def test_start_creates_attempt_and_paper(self):
        attempt = self.start()
        self.assertEqual(attempt.items.count(), 4)
        page = self.client.get(reverse("take_exam", args=[attempt.id]))
        self.assertEqual(page.status_code, 200)

    def test_all_correct_gets_full_marks(self):
        attempt = self.start()
        self.client.post(reverse("submit_exam", args=[attempt.id]), self.correct_form_data(attempt))
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)
        self.assertEqual(attempt.score, 6)
        self.assertEqual(attempt.answers.count(), 4)

    def test_blank_submission_scores_zero(self):
        attempt = self.start()
        self.client.post(reverse("submit_exam", args=[attempt.id]))
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 0)
        self.assertEqual(attempt.answers.filter(is_correct=False).count(), 4)

    def test_partial_multi_answer_gets_no_marks(self):
        attempt = self.start()
        data = self.correct_form_data(attempt)
        multi = Question.objects.get(question_type="MULTI")
        data[f"q_{multi.id}"] = [str(multi.choices.filter(is_correct=True).first().id)]
        self.client.post(reverse("submit_exam", args=[attempt.id]), data)
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 4)  # 6 minus the 2-mark MULTI question

    def test_submitting_twice_does_not_change_score(self):
        attempt = self.start()
        url = reverse("submit_exam", args=[attempt.id])
        self.client.post(url, self.correct_form_data(attempt))
        self.client.post(url)  # second submit with nothing
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 6)

    def test_autosave_then_submit_keeps_saved_answer(self):
        attempt = self.start()
        q = Question.objects.get(question_type="MCQ")
        correct = q.choices.get(is_correct=True)
        response = self.client.post(
            reverse("save_answer", args=[attempt.id]),
            data=json.dumps({"question_id": q.id, "choice_ids": [correct.id], "text": ""}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.client.post(reverse("submit_exam", args=[attempt.id]))
        attempt.refresh_from_db()
        self.assertEqual(attempt.score, 1)

    def test_autosave_rejects_choice_from_another_question(self):
        attempt = self.start()
        mcq = Question.objects.get(question_type="MCQ")
        foreign = Question.objects.get(question_type="TF").choices.first()
        response = self.client.post(
            reverse("save_answer", args=[attempt.id]),
            data=json.dumps({"question_id": mcq.id, "choice_ids": [foreign.id], "text": ""}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_expired_attempt_is_graded_when_opened(self):
        attempt = self.start()
        Attempt.objects.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(minutes=45))
        response = self.client.get(reverse("take_exam", args=[attempt.id]))
        self.assertRedirects(response, reverse("result", args=[attempt.id]))
        attempt.refresh_from_db()
        self.assertIsNotNone(attempt.submitted_at)

    def test_cannot_open_someone_elses_attempt(self):
        attempt = self.start()
        self.client.logout()
        self.client.login(username="oth", password="pass12345")
        response = self.client.get(reverse("take_exam", args=[attempt.id]))
        self.assertEqual(response.status_code, 404)

    def test_cannot_start_after_window_closes(self):
        self.exam.end_time = timezone.now() - timedelta(minutes=5)
        self.exam.save()
        self.client.login(username="stu", password="pass12345")
        self.client.post(reverse("start_exam", args=[self.exam.id]))
        self.assertFalse(Attempt.objects.filter(exam=self.exam, student=self.student).exists())

    def test_result_page_hides_answers(self):
        attempt = self.start()
        self.client.post(reverse("submit_exam", args=[attempt.id]), self.correct_form_data(attempt))
        response = self.client.get(reverse("result", args=[attempt.id]))
        self.assertContains(response, "6")
        self.assertNotContains(response, "Normalization")
