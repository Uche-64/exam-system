from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from detection.models import FlagEvent
from .lecturer import _safe
from .models import (
    Attempt, Choice, Course, Exam, ExamBlueprintRule, Question, Topic,
)
from .services import finalize_attempt, generate_paper


class LecturerTests(TestCase):
    def setUp(self):
        User = get_user_model()

        def make_user(name, role):
            return User.objects.create_user(username=name, password="pass12345", role=role)

        self.lec = make_user("lec", "LECTURER")
        self.lec2 = make_user("lec2", "LECTURER")
        self.stu = make_user("stu", "STUDENT")
        self.admin = make_user("adm", "ADMIN")
        self.course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=self.lec)
        self.course2 = Course.objects.create(code="CSC401", title="Other Course", lecturer=self.lec2)
        self.course.students.add(self.stu)
        topic = Topic.objects.create(course=self.course, name="General")
        self.question = Question.objects.create(
            course=self.course, topic=topic, question_type="TF", text="True is true", marks=1,
        )
        Choice.objects.create(question=self.question, text="True", is_correct=True)
        Choice.objects.create(question=self.question, text="False", is_correct=False)

        now = timezone.now()

        def make_exam(course, title):
            return Exam.objects.create(
                course=course, title=title, duration_minutes=30,
                start_time=now - timedelta(hours=1), end_time=now + timedelta(hours=1),
                is_published=True,
            )

        self.exam = make_exam(self.course, "Mine exam")
        self.exam2 = make_exam(self.course2, "Theirs exam")
        ExamBlueprintRule.objects.create(exam=self.exam, topic=topic, num_questions=1)
        self.attempt = Attempt.objects.create(exam=self.exam, student=self.stu)
        generate_paper(self.attempt)
        finalize_attempt(self.attempt)

    def flag(self, event_type, times=1, detail=None):
        for _ in range(times):
            FlagEvent.objects.create(attempt=self.attempt, event_type=event_type, detail=detail or {})

    def test_anonymous_goes_to_login(self):
        response = self.client.get("/lecturer/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_student_is_sent_back_to_student_dashboard(self):
        self.client.force_login(self.stu)
        response = self.client.get("/lecturer/")
        self.assertRedirects(response, "/dashboard/", fetch_redirect_response=False)

    def test_lecturer_is_sent_from_student_dashboard_to_lecturer_dashboard(self):
        self.client.force_login(self.lec)
        response = self.client.get("/dashboard/")
        self.assertRedirects(response, "/lecturer/", fetch_redirect_response=False)

    def test_lecturer_sees_only_own_exams(self):
        self.client.force_login(self.lec)
        response = self.client.get("/lecturer/")
        self.assertContains(response, "Mine exam")
        self.assertNotContains(response, "Theirs exam")

    def test_admin_sees_all_exams(self):
        self.client.force_login(self.admin)
        response = self.client.get("/lecturer/")
        self.assertContains(response, "Mine exam")
        self.assertContains(response, "Theirs exam")

    def test_other_lecturers_exam_is_404(self):
        self.client.force_login(self.lec)
        self.assertEqual(self.client.get(f"/lecturer/exams/{self.exam2.id}/").status_code, 404)

    def test_other_lecturers_attempt_is_404(self):
        self.client.force_login(self.lec2)
        self.assertEqual(self.client.get(f"/lecturer/attempts/{self.attempt.id}/").status_code, 404)

    def test_results_show_medium_risk_for_three_tab_switches(self):
        self.flag("TAB_SWITCH", times=3, detail={"reason": "hidden"})  # 3 x 2 = 6 points
        self.client.force_login(self.lec)
        response = self.client.get(f"/lecturer/exams/{self.exam.id}/")
        self.assertContains(response, "risk-Medium")

    def test_results_show_no_risk_without_flags(self):
        self.client.force_login(self.lec)
        response = self.client.get(f"/lecturer/exams/{self.exam.id}/")
        self.assertContains(response, "risk-None")

    def test_csv_export(self):
        self.flag("TAB_SWITCH", times=3, detail={"reason": "hidden"})
        self.client.force_login(self.lec)
        response = self.client.get(f"/lecturer/exams/{self.exam.id}/export.csv")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        body = response.content.decode()
        self.assertIn("risk_level", body)
        self.assertIn("stu", body)
        self.assertIn("Medium", body)

    def test_csv_cells_are_protected_from_formulas(self):
        self.assertEqual(_safe("=1+1"), "'=1+1")
        self.assertEqual(_safe("@cmd"), "'@cmd")
        self.assertEqual(_safe("plain"), "plain")

    def test_attempt_detail_shows_timeline_and_answers(self):
        self.flag("TAB_SWITCH", detail={"reason": "hidden"})
        self.flag(
            "FAST_ANSWER",
            detail={"question_id": self.question.id, "seconds": 1, "minimum_expected": 2.0},
        )
        self.client.force_login(self.lec)
        response = self.client.get(f"/lecturer/attempts/{self.attempt.id}/")
        self.assertContains(response, "Switched to another tab")
        self.assertContains(response, "Answered correctly in 1s")
        self.assertContains(response, "True is true")
