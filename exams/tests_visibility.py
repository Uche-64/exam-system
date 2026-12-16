from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .models import Course, Exam


class VisibilityTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.lec = User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.stu = User.objects.create_user(username="stu", password="pass12345", role="STUDENT")
        self.other = User.objects.create_user(username="oth", password="pass12345", role="STUDENT")
        self.admin = User.objects.create_superuser(username="root", password="pass12345")
        self.course = Course.objects.create(code="CSC101", title="Programming 101", lecturer=self.lec)
        now = timezone.now()
        self.exam = Exam.objects.create(
            course=self.course, title="Midterm", duration_minutes=20, is_published=False,
            start_time=now + timedelta(days=1), end_time=now + timedelta(days=2),
        )

    def titles(self, user):
        self.client.force_login(user)
        return [e["title"] for e in self.client.get("/api/exams/").json()]

    def test_exam_is_visible_only_when_enrolled_and_published(self):
        self.course.students.add(self.stu)
        self.assertEqual(self.titles(self.stu), [])             # enrolled, but not published
        self.exam.is_published = True
        self.exam.save()
        self.assertEqual(self.titles(self.stu), ["Midterm"])    # published and enrolled (even before it opens)
        self.assertEqual(self.titles(self.other), [])           # published, but not enrolled

    def test_courses_endpoint_lists_enrolled_courses(self):
        self.client.force_login(self.stu)
        self.assertEqual(self.client.get("/api/courses/").json(), [])
        self.course.students.add(self.stu)
        self.assertEqual(self.client.get("/api/courses/").json(), [{"code": "CSC101", "title": "Programming 101"}])

    def test_exam_page_explains_who_can_see_it(self):
        self.client.force_login(self.admin)
        url = f"/admin/exams/exam/{self.exam.id}/change/"
        self.assertContains(self.client.get(url), "NOT published")
        self.exam.is_published = True
        self.exam.save()
        self.assertContains(self.client.get(url), "no students are enrolled")
        self.course.students.add(self.stu)
        self.assertContains(self.client.get(url), "stu")

    def test_publish_action(self):
        self.client.force_login(self.admin)
        self.client.post("/admin/exams/exam/", {"action": "publish_exams", "_selected_action": [self.exam.id]})
        self.exam.refresh_from_db()
        self.assertTrue(self.exam.is_published)

    def test_enrol_all_students_action(self):
        self.client.force_login(self.admin)
        self.client.post("/admin/exams/course/", {"action": "enrol_all_students", "_selected_action": [self.course.id]})
        self.assertEqual(sorted(self.course.students.values_list("username", flat=True)), ["oth", "stu"])

    def test_course_and_exam_lists_open(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/admin/exams/course/"), "CSC101")
        self.assertContains(self.client.get("/admin/exams/exam/"), "Midterm")
