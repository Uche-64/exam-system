import csv
import secrets

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from exams.models import Course

# No 0/O, 1/l/I: easier for students to type from a printed list.
ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class Command(BaseCommand):
    help = ("Create anonymous student accounts for a pilot exam and save their passwords to a CSV file. "
            "Accounts that already exist are only enrolled in the course, never changed.")

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=10, help="How many accounts to create")
        parser.add_argument("--prefix", default="pilot", help="Username prefix, e.g. pilot -> pilot01")
        parser.add_argument("--course", default=None, help="Course code to enrol the students in")
        parser.add_argument("--out", default="pilot_credentials.csv", help="Where to save usernames and passwords")

    def handle(self, *args, **options):
        course = None
        if options["course"]:
            try:
                course = Course.objects.get(code=options["course"])
            except Course.DoesNotExist:
                raise CommandError(f"Course '{options['course']}' does not exist. Create it in the admin first.")

        User = get_user_model()
        rows = []
        for i in range(1, options["count"] + 1):
            username = f"{options['prefix']}{i:02d}"
            existing = User.objects.filter(username=username).first()
            if existing is not None:
                if course and existing.role == "STUDENT":
                    course.students.add(existing)
                    self.stdout.write(f"{username} already exists: enrolled in {course.code}, password unchanged")
                else:
                    self.stdout.write(f"Skipped {username}: it already exists")
                continue
            password = "".join(secrets.choice(ALPHABET) for _ in range(10))
            user = User.objects.create_user(
                username=username, password=password, role="STUDENT",
                first_name="Pilot", last_name=f"Student {i:02d}",
            )
            if course:
                course.students.add(user)
            rows.append((username, password))

        if rows:
            with open(options["out"], "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["username", "password"])
                writer.writerows(rows)
            self.stdout.write(self.style.SUCCESS(
                f"Created {len(rows)} account(s). Passwords saved to {options['out']} - keep that file private."
            ))
        else:
            # Never overwrite an earlier credentials file: passwords cannot be recovered later.
            self.stdout.write("No new accounts were created, so the credentials file was left unchanged.")
