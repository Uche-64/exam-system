import csv

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from exams.models import Choice, Course, Question, Topic

LETTERS = "ABCDEF"
TYPES = {"MCQ", "MULTI", "TF", "SHORT"}
DIFFICULTIES = {"EASY", "MEDIUM", "HARD"}


class Command(BaseCommand):
    help = "Import questions from a CSV file into a course's question bank."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", help="Path to the CSV file")
        parser.add_argument("--course", required=True, help="Course code, e.g. CSC315")
        parser.add_argument("--user", default=None, help="Username to record as author")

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

        created, errors = 0, []
        try:
            with open(options["csv_path"], newline="", encoding="utf-8-sig") as f:
                for line_no, row in enumerate(csv.DictReader(f), start=2):
                    try:
                        with transaction.atomic():
                            self.import_row(row, course, creator)
                        created += 1
                    except ValueError as exc:
                        errors.append(f"Line {line_no}: {exc}")
        except FileNotFoundError:
            raise CommandError(f"File not found: {options['csv_path']}")

        self.stdout.write(self.style.SUCCESS(f"Imported {created} question(s)."))
        for message in errors:
            self.stdout.write(self.style.ERROR(message))

    def import_row(self, row, course, creator):
        row = {
            (k or "").strip().lower(): (v.strip() if isinstance(v, str) else "")
            for k, v in row.items()
        }
        qtype = row.get("type", "").upper()
        if qtype not in TYPES:
            raise ValueError(f"unknown type '{qtype}' (use MCQ, MULTI, TF or SHORT)")
        difficulty = (row.get("difficulty") or "MEDIUM").upper()
        if difficulty not in DIFFICULTIES:
            raise ValueError(f"unknown difficulty '{difficulty}'")
        text = row.get("question", "")
        topic_name = row.get("topic", "")
        if not text:
            raise ValueError("question text is empty")
        if not topic_name:
            raise ValueError("topic is empty")
        try:
            marks = int(row.get("marks") or 1)
        except ValueError:
            raise ValueError("marks must be a whole number")

        correct = row.get("correct", "")
        options = [
            (letter, row.get(f"option_{letter.lower()}", ""))
            for letter in LETTERS
        ]
        options = [(letter, t) for letter, t in options if t]

        accepted, choices = [], []
        if qtype in ("MCQ", "MULTI"):
            if len(options) < 2:
                raise ValueError("needs at least two options")
            picked = {x.strip().upper() for x in correct.split(",") if x.strip()}
            valid = {letter for letter, _ in options}
            if not picked or not picked <= valid:
                raise ValueError(f"'correct' must use option letters from {sorted(valid)}")
            if qtype == "MCQ" and len(picked) != 1:
                raise ValueError("MCQ needs exactly one correct option")
            choices = [(t, letter in picked) for letter, t in options]
        elif qtype == "TF":
            if correct.lower() not in ("true", "false"):
                raise ValueError("'correct' must be true or false")
            choices = [("True", correct.lower() == "true"), ("False", correct.lower() == "false")]
        else:
            accepted = [a.strip() for a in correct.split("|") if a.strip()]
            if not accepted:
                raise ValueError("short answer needs accepted answer(s) in 'correct' (separate with |)")

        topic, _ = Topic.objects.get_or_create(course=course, name=topic_name)
        question = Question.objects.create(
            course=course, topic=topic, question_type=qtype, text=text,
            difficulty=difficulty, marks=marks, explanation=row.get("explanation", ""),
            accepted_answers=accepted, created_by=creator,
        )
        Choice.objects.bulk_create(
            [Choice(question=question, text=t, is_correct=c) for t, c in choices]
        )
