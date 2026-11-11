from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from .models import (
    Attempt, Choice, Course, Exam, ExamBlueprintRule, Question, Topic,
)
from .services import InsufficientQuestionsError, generate_paper


class GeneratePaperTests(TestCase):
    def setUp(self):
        User = get_user_model()
        lecturer = User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.student = User.objects.create_user(username="stu", password="pass12345", role="STUDENT")
        self.course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=lecturer)
        self.topic = Topic.objects.create(course=self.course, name="SQL")

        for i in range(10):
            q = Question.objects.create(
                course=self.course, topic=self.topic, text=f"Question {i}",
                question_type="MCQ", difficulty="EASY", marks=1,
            )
            for j in range(4):
                Choice.objects.create(question=q, text=f"Option {j}", is_correct=(j == 0))

        now = timezone.now()
        self.exam = Exam.objects.create(
            course=self.course, title="Test exam", duration_minutes=30,
            start_time=now, end_time=now + timedelta(hours=1),
        )
        self.rule = ExamBlueprintRule.objects.create(
            exam=self.exam, topic=self.topic, difficulty="EASY", num_questions=5,
        )
        self.attempt = Attempt.objects.create(exam=self.exam, student=self.student)

    def test_paper_has_distinct_questions_and_valid_options(self):
        items = generate_paper(self.attempt)
        self.assertEqual(len(items), 5)
        self.assertEqual(len({item.question_id for item in items}), 5)
        for item in items:
            expected = set(item.question.choices.values_list("id", flat=True))
            self.assertEqual(set(item.option_order), expected)

    def test_paper_is_stable_when_generated_twice(self):
        first = [i.question_id for i in generate_paper(self.attempt)]
        second = [i.question_id for i in generate_paper(self.attempt)]
        self.assertEqual(first, second)

    def test_error_when_bank_is_too_small(self):
        self.rule.num_questions = 20
        self.rule.save()
        with self.assertRaises(InsufficientQuestionsError):
            generate_paper(self.attempt)
