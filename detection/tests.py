from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from exams.models import Choice, Course, Exam, ExamBlueprintRule, Question, Topic
from .models import FlagEvent


class DetectionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        lecturer = User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.student = User.objects.create_user(username="stu", password="pass12345", role="STUDENT")
        self.other = User.objects.create_user(username="oth", password="pass12345", role="STUDENT")
        course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=lecturer)
        course.students.add(self.student, self.other)
        topic = Topic.objects.create(course=course, name="General")

        def make(qtype, text, marks, options=(), accepted=()):
            q = Question.objects.create(
                course=course, topic=topic, question_type=qtype, text=text,
                marks=marks, accepted_answers=list(accepted),
            )
            for opt_text, ok in options:
                Choice.objects.create(question=q, text=opt_text, is_correct=ok)

        make("MCQ", "Pick B", 1, [("A", False), ("B", True), ("C", False)])
        make("MULTI", "Pick A and C", 2, [("A", True), ("B", False), ("C", True), ("D", False)])
        make("TF", "True is true", 1, [("True", True), ("False", False)])
        make("SHORT", "Spell it", 2, accepted=["Normalization"])

        now = timezone.now()
        self.exam = Exam.objects.create(
            course=course, title="Detection exam", duration_minutes=30,
            start_time=now - timedelta(hours=1), end_time=now + timedelta(hours=1),
            is_published=True,
        )
        ExamBlueprintRule.objects.create(exam=self.exam, topic=topic, num_questions=4)
        self.client = APIClient()

    def start(self):
        self.client.force_login(self.student)
        return self.client.post(f"/api/exams/{self.exam.id}/start/").json()["attempt_id"]

    def entries(self, seconds, correct=True):
        out = []
        for q in Question.objects.all():
            if not correct:
                out.append({"question_id": q.id, "choice_ids": [], "text": "", "time_spent": seconds})
            elif q.question_type == "SHORT":
                out.append({"question_id": q.id, "choice_ids": [], "text": "Normalization", "time_spent": seconds})
            else:
                ids = list(q.choices.filter(is_correct=True).values_list("id", flat=True))
                out.append({"question_id": q.id, "choice_ids": ids, "text": "", "time_spent": seconds})
        return out

    def submit(self, attempt_id, entries):
        return self.client.post(f"/api/attempts/{attempt_id}/submit/", {"answers": entries}, format="json")

    def flags(self, attempt_id):
        return FlagEvent.objects.filter(attempt_id=attempt_id, event_type="FAST_ANSWER")

    # ---- events reported by the browser
    def test_student_can_log_tab_switch(self):
        attempt_id = self.start()
        response = self.client.post(
            "/api/detection/events/",
            {"attempt": attempt_id, "event_type": "TAB_SWITCH", "detail": {"reason": "hidden"}},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(FlagEvent.objects.filter(attempt_id=attempt_id).count(), 1)

    def test_browser_cannot_log_server_only_event(self):
        attempt_id = self.start()
        response = self.client.post(
            "/api/detection/events/",
            {"attempt": attempt_id, "event_type": "FAST_ANSWER", "detail": {}}, format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_cannot_log_for_another_students_attempt(self):
        attempt_id = self.start()
        other_client = APIClient()
        other_client.force_login(self.other)
        response = other_client.post(
            "/api/detection/events/",
            {"attempt": attempt_id, "event_type": "TAB_SWITCH", "detail": {}}, format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_cannot_log_after_submission(self):
        attempt_id = self.start()
        self.submit(attempt_id, self.entries(60))
        response = self.client.post(
            "/api/detection/events/",
            {"attempt": attempt_id, "event_type": "TAB_SWITCH", "detail": {}}, format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_oversized_detail_is_rejected(self):
        attempt_id = self.start()
        response = self.client.post(
            "/api/detection/events/",
            {"attempt": attempt_id, "event_type": "COPY_PASTE", "detail": {"x": "a" * 1000}},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    # ---- timing analysis on submit
    def test_fast_correct_answers_are_flagged(self):
        attempt_id = self.start()
        self.submit(attempt_id, self.entries(1))
        self.assertEqual(self.flags(attempt_id).count(), 4)

    def test_slow_answers_are_not_flagged(self):
        attempt_id = self.start()
        self.submit(attempt_id, self.entries(60))
        self.assertEqual(self.flags(attempt_id).count(), 0)

    def test_no_timing_data_means_no_flags(self):
        attempt_id = self.start()
        self.submit(attempt_id, self.entries(0))
        self.assertEqual(self.flags(attempt_id).count(), 0)

    def test_fast_wrong_answers_are_not_flagged(self):
        attempt_id = self.start()
        self.submit(attempt_id, self.entries(1, correct=False))
        self.assertEqual(self.flags(attempt_id).count(), 0)
