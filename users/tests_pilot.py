import csv
import os
import tempfile
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase

from exams.models import Course


class PilotUsersTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        lecturer = self.User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=lecturer)

    def run_command(self, **kwargs):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "credentials.csv")
            call_command("create_pilot_users", out=path, stdout=StringIO(), **kwargs)
            with open(path, newline="") as f:
                return list(csv.DictReader(f))

    def test_creates_students_with_working_passwords_and_enrols_them(self):
        rows = self.run_command(count=3, prefix="pilot", course="CSC315")
        self.assertEqual(len(rows), 3)
        for row in rows:
            user = self.User.objects.get(username=row["username"])
            self.assertEqual(user.role, "STUDENT")
            self.assertTrue(user.check_password(row["password"]))
        self.assertEqual(self.course.students.count(), 3)

    def test_existing_usernames_are_skipped(self):
        self.User.objects.create_user(username="pilot01", password="pass12345", role="STUDENT")
        rows = self.run_command(count=2, prefix="pilot")
        self.assertEqual([r["username"] for r in rows], ["pilot02"])

    def test_unknown_course_is_an_error(self):
        with self.assertRaises(CommandError):
            call_command("create_pilot_users", count=1, course="NOPE", out="unused.csv", stdout=StringIO())

    def test_existing_students_can_be_enrolled_in_another_course(self):
        self.run_command(count=3, prefix="pilot", course="CSC315")
        other = Course.objects.create(code="CSC201", title="Data Structures", lecturer=self.course.lecturer)
        call_command("create_pilot_users", count=3, prefix="pilot", course="CSC201",
                     out="unused.csv", stdout=StringIO())
        self.assertEqual(other.students.count(), 3)
        self.assertFalse(os.path.exists("unused.csv"))  # nothing new, so no file is written


class HealthCheckTests(TestCase):
    def test_healthz_is_ok(self):
        response = self.client.get("/healthz/")
        self.assertEqual(response.status_code, 200)
