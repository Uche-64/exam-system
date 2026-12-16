from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from exams.models import Choice, Course, Exam, ExamBlueprintRule, Question, Topic
from .models import FlagEvent
from .risk import risk_for


class CameraTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.lec = User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.stu = User.objects.create_user(username="stu", password="pass12345", role="STUDENT")
        course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=self.lec)
        course.students.add(self.stu)
        topic = Topic.objects.create(course=course, name="General")
        q = Question.objects.create(course=course, topic=topic, question_type="TF", text="True is true", marks=1)
        Choice.objects.create(question=q, text="True", is_correct=True)
        Choice.objects.create(question=q, text="False", is_correct=False)
        now = timezone.now()
        self.exam = Exam.objects.create(
            course=course, title="Camera exam", duration_minutes=30,
            start_time=now - timedelta(hours=1), end_time=now + timedelta(hours=1), is_published=True,
        )
        ExamBlueprintRule.objects.create(exam=self.exam, topic=topic, num_questions=1)
        self.client = APIClient()

    def start(self):
        self.client.force_login(self.stu)
        return self.client.post(f"/api/exams/{self.exam.id}/start/").json()["attempt_id"]

    def post_event(self, attempt_id, event_type, detail):
        return self.client.post(
            "/api/detection/events/",
            {"attempt": attempt_id, "event_type": event_type, "detail": detail}, format="json",
        )

    def test_camera_is_off_by_default(self):
        self.client.force_login(self.stu)
        self.assertEqual(self.client.get("/api/exams/").json()[0]["camera_mode"], "OFF")
        attempt_id = self.start()
        self.assertEqual(self.client.get(f"/api/attempts/{attempt_id}/").json()["camera_mode"], "OFF")

    def test_camera_mode_reaches_the_app(self):
        self.exam.camera_mode = "REQUIRED"
        self.exam.save()
        attempt_id = self.start()
        self.assertEqual(self.client.get(f"/api/attempts/{attempt_id}/").json()["camera_mode"], "REQUIRED")
        self.assertEqual(self.client.get("/api/exams/").json()[0]["camera_mode"], "REQUIRED")

    def test_browser_can_log_camera_events(self):
        attempt_id = self.start()
        for event_type, detail in (
            ("NO_FACE", {"seconds": 5}), ("MULTIPLE_FACES", {"faces": 2, "seconds": 3}), ("CAMERA_OFF", {"reason": "denied"}),
        ):
            self.assertEqual(self.post_event(attempt_id, event_type, detail).status_code, 201, event_type)
        self.assertEqual(FlagEvent.objects.filter(attempt_id=attempt_id).count(), 3)

    def test_camera_events_add_risk_points(self):
        risk = risk_for({"NO_FACE": 1, "MULTIPLE_FACES": 1, "CAMERA_OFF": 1})
        self.assertEqual(risk["points"], 7)
        self.assertEqual(risk["level"], "Medium")

    def test_lecturer_sees_camera_flags(self):
        attempt_id = self.start()
        self.post_event(attempt_id, "NO_FACE", {"seconds": 5})
        self.client.post(f"/api/attempts/{attempt_id}/submit/", {"answers": []}, format="json")
        self.client.force_login(self.lec)
        self.assertContains(self.client.get(f"/lecturer/exams/{self.exam.id}/"), "Camera")
        self.assertContains(self.client.get(f"/lecturer/attempts/{attempt_id}/"), "No face seen for 5s")
        self.assertIn("camera_flags", self.client.get(f"/lecturer/exams/{self.exam.id}/export.csv").content.decode())
