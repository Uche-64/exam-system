from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import (
    Attempt, Choice, Course, Exam, ExamBlueprintRule, Question, Topic,
)


class ApiTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.lecturer = User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.student = User.objects.create_user(username="stu", password="pass12345", role="STUDENT")
        self.other = User.objects.create_user(username="oth", password="pass12345", role="STUDENT")
        self.course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=self.lecturer)
        self.course.students.add(self.student, self.other)
        topic = Topic.objects.create(course=self.course, name="General")

        def make(qtype, text, marks, options=(), accepted=()):
            q = Question.objects.create(
                course=self.course, topic=topic, question_type=qtype, text=text,
                marks=marks, accepted_answers=list(accepted),
            )
            for opt_text, ok in options:
                Choice.objects.create(question=q, text=opt_text, is_correct=ok)

        make("MCQ", "Pick B", 1, [("A", False), ("B", True), ("C", False)])
        make("MULTI", "Pick A and C", 2, [("A", True), ("B", False), ("C", True), ("D", False)])
        make("TF", "True is true", 1, [("True", True), ("False", False)])
        make("SHORT", "Spell it", 2, accepted=["Normalization", "Normalisation"])

        now = timezone.now()
        self.exam = Exam.objects.create(
            course=self.course, title="API exam", duration_minutes=30,
            start_time=now - timedelta(hours=1), end_time=now + timedelta(hours=1),
            is_published=True,
        )
        ExamBlueprintRule.objects.create(exam=self.exam, topic=topic, num_questions=4)
        self.client = APIClient()

    def start(self):
        self.client.force_login(self.student)
        response = self.client.post(f"/api/exams/{self.exam.id}/start/")
        self.assertEqual(response.status_code, 200)
        return response.json()["attempt_id"]

    def correct_answers(self):
        entries = []
        for q in Question.objects.all():
            if q.question_type == "SHORT":
                entries.append({"question_id": q.id, "choice_ids": [], "text": "Normalization"})
            else:
                ids = list(q.choices.filter(is_correct=True).values_list("id", flat=True))
                entries.append({"question_id": q.id, "choice_ids": ids, "text": ""})
        return entries

    def test_login_is_required(self):
        self.assertIn(self.client.get("/api/exams/").status_code, (401, 403))

    def test_lecturer_cannot_use_student_api(self):
        self.client.force_login(self.lecturer)
        self.assertEqual(self.client.get("/api/exams/").status_code, 403)

    def test_exam_list_shows_open_exam(self):
        self.client.force_login(self.student)
        data = self.client.get("/api/exams/").json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["state"], "open")
        self.assertEqual(data[0]["total_questions"], 4)

    def test_login_endpoint_checks_csrf_and_logs_in(self):
        client = APIClient(enforce_csrf_checks=True)
        client.get("/api/auth/csrf/")
        token = client.cookies["csrftoken"].value
        creds = {"username": "stu", "password": "pass12345"}
        self.assertEqual(client.post("/api/auth/login/", creds, format="json").status_code, 403)
        good = client.post("/api/auth/login/", creds, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.json()["username"], "stu")
        self.assertEqual(client.get("/api/auth/me/").status_code, 200)

    def test_full_flow_through_api(self):
        attempt_id = self.start()
        paper = self.client.get(f"/api/attempts/{attempt_id}/")
        body = paper.content.decode()
        self.assertEqual(len(paper.json()["questions"]), 4)
        self.assertLessEqual(paper.json()["remaining_seconds"], 30 * 60)
        self.assertNotIn("is_correct", body)       # correct answers never sent
        self.assertNotIn("Normalisation", body)    # accepted short answers never sent

        entries = self.correct_answers()
        saved = self.client.post(f"/api/attempts/{attempt_id}/answer/", entries[0], format="json")
        self.assertEqual(saved.status_code, 200)

        result = self.client.post(
            f"/api/attempts/{attempt_id}/submit/", {"answers": entries}, format="json",
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["score"], 6.0)
        self.assertEqual(result.json()["correct_count"], 4)

        again = self.client.get(f"/api/attempts/{attempt_id}/result/")
        self.assertEqual(again.json()["score"], 6.0)
        self.assertTrue(self.client.get(f"/api/attempts/{attempt_id}/").json()["submitted"])

    def test_answer_with_foreign_choice_is_rejected(self):
        attempt_id = self.start()
        mcq = Question.objects.get(question_type="MCQ")
        foreign = Question.objects.get(question_type="TF").choices.first()
        response = self.client.post(
            f"/api/attempts/{attempt_id}/answer/",
            {"question_id": mcq.id, "choice_ids": [foreign.id]}, format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_other_student_cannot_open_attempt(self):
        attempt_id = self.start()
        other_client = APIClient()
        other_client.force_login(self.other)
        self.assertEqual(other_client.get(f"/api/attempts/{attempt_id}/").status_code, 404)

    def test_cannot_start_closed_exam(self):
        self.exam.end_time = timezone.now() - timedelta(minutes=5)
        self.exam.save()
        self.client.force_login(self.student)
        response = self.client.post(f"/api/exams/{self.exam.id}/start/")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Attempt.objects.filter(exam=self.exam, student=self.student).exists())
