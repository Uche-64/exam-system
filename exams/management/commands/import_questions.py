import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from exams.importing import ImportProblem, import_rows, rows_from_bytes
from exams.models import Course


class Command(BaseCommand):
    help = "Import questions from a CSV or JSON file into a course's question bank."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", help="Path to the CSV or JSON file")
        parser.add_argument("--course", required=True, help="Course code, e.g. CSC315")
        parser.add_argument("--user", default=None, help="Username to record as author")
        parser.add_argument("--default-topic", default="", help="Topic for questions that have none")
        parser.add_argument("--check", action="store_true", help="Only check the file; save nothing")

    def handle(self, *args, **options):
        try:
            course = Course.objects.get(code=options["course"])
        except Course.DoesNotExist:
            raise CommandError(f"Course '{options['course']}' does not exist. Create it in the admin first.")
        creator = None
        if options["user"]:
            creator = get_user_model().objects.filter(username=options["user"]).first()
            if creator is None:
                raise CommandError(f"User '{options['user']}' not found.")
        try:
            with open(options["csv_path"], "rb") as f:
                rows = rows_from_bytes(f.read(), os.path.basename(options["csv_path"]))
        except FileNotFoundError:
            raise CommandError(f"File not found: {options['csv_path']}")
        except ImportProblem as exc:
            raise CommandError(str(exc))

        result = import_rows(rows, course, creator, default_topic=options["default_topic"], dry_run=options["check"])
        verb = "Would import" if result["dry_run"] else "Imported"
        count = result["valid"] if result["dry_run"] else result["created"]
        self.stdout.write(self.style.SUCCESS(f"{verb} {count} question(s)."))
        if result["duplicates"]:
            self.stdout.write(f"Skipped {result['duplicates']} question(s) already in the course.")
        for message in result["warnings"]:
            self.stdout.write(self.style.WARNING(message))
        for line, message in result["errors"]:
            self.stdout.write(self.style.ERROR(f"Line {line}: {message}"))
        if result["error_count"] > len(result["errors"]):
            self.stdout.write(self.style.ERROR(f"...and {result['error_count'] - len(result['errors'])} more problem rows."))
