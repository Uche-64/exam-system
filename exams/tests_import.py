from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from .importing import import_rows, rows_from_bytes
from .models import Course, Question


class ImportTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.lecturer = User.objects.create_user(username="lec", password="pass12345", role="LECTURER")
        self.course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=self.lecturer)

    def load(self, text, name="q.csv", **kwargs):
        return import_rows(rows_from_bytes(text.encode(), name), self.course, **kwargs)

    OWN = (
        "topic,type,difficulty,marks,question,option_a,option_b,option_c,option_d,correct,explanation\n"
        "SQL,MCQ,EASY,1,Which removes duplicates?,ALL,DISTINCT,UNIQUE,GROUP,B,DISTINCT does.\n"
        'SQL,MULTI,MEDIUM,2,Select aggregates.,COUNT,AVG,JOIN,SUM,"A,B,D",Aggregates.\n'
        "SQL,TF,EASY,1,A PRIMARY KEY can be NULL.,,,,,false,No.\n"
        "SQL,SHORT,EASY,1,What does SQL stand for?,,,,,Structured Query Language,Yes.\n"
    )

    def test_our_own_format_is_imported_with_correct_answers(self):
        result = self.load(self.OWN, dry_run=False)
        self.assertEqual(result["created"], 4)
        mcq = Question.objects.get(question_type="MCQ")
        self.assertEqual([c.text for c in mcq.choices.filter(is_correct=True)], ["DISTINCT"])
        multi = Question.objects.get(question_type="MULTI")
        self.assertEqual(sorted(c.text for c in multi.choices.filter(is_correct=True)), ["AVG", "COUNT", "SUM"])
        self.assertTrue(Question.objects.get(question_type="TF").choices.get(text="False").is_correct)
        self.assertEqual(Question.objects.get(question_type="SHORT").accepted_answers, ["Structured Query Language"])

    def test_check_only_saves_nothing(self):
        result = self.load(self.OWN, dry_run=True)
        self.assertEqual(result["valid"], 4)
        self.assertEqual(Question.objects.count(), 0)

    def test_uploading_twice_skips_duplicates(self):
        self.load(self.OWN, dry_run=False)
        again = self.load(self.OWN, dry_run=False)
        self.assertEqual((again["created"], again["duplicates"]), (0, 4))
        self.assertEqual(Question.objects.count(), 4)

    def test_public_dataset_columns_and_answer_styles(self):
        text = (
            "Question,A,B,C,D,Answer,Category,Level\n"
            "Capital of France?,Paris,Rome,Madrid,Berlin,A,Geography,Hard\n"
            "2 + 2 = ?,3,4,5,6,4,Maths,Easy\n"
        )
        self.load(text, dry_run=False)
        first = Question.objects.get(text="Capital of France?")
        self.assertEqual((first.topic.name, first.difficulty, first.marks), ("Geography", "HARD", 3))
        self.assertEqual([c.text for c in first.choices.filter(is_correct=True)], ["Paris"])
        second = Question.objects.get(text="2 + 2 = ?")
        self.assertEqual([c.text for c in second.choices.filter(is_correct=True)], ["4"])

    def test_numeric_answers_are_zero_or_one_based(self):
        one_based = '[{"question": "q1", "options": ["x", "y", "z"], "answer": 3}]'
        zero_based = '[{"question": "q2", "options": ["x", "y", "z"], "answer": 0}, {"question": "q3", "options": ["x", "y", "z"], "answer": 2}]'
        self.load(one_based, "a.json", dry_run=False)
        self.load(zero_based, "b.json", dry_run=False)
        correct = lambda t: [c.text for c in Question.objects.get(text=t).choices.filter(is_correct=True)]
        self.assertEqual(correct("q1"), ["z"])
        self.assertEqual(correct("q2"), ["x"])
        self.assertEqual(correct("q3"), ["z"])

    def test_json_with_questions_key(self):
        text = '{"questions": [{"question": "Pick b", "options": {"A": "one", "B": "two"}, "answer": "B"}]}'
        self.load(text, "d.json", dry_run=False)
        self.assertEqual([c.text for c in Question.objects.get().choices.filter(is_correct=True)], ["two"])

    def test_long_answers_and_bad_rows_are_reported_not_saved(self):
        text = "question,answer\nWrite a function,\"" + "x" * 150 + "\"\nGood one,fine\n"
        result = self.load(text, dry_run=False)
        self.assertEqual((result["created"], result["error_count"]), (1, 1))

    def test_default_topic_is_used_when_file_has_none(self):
        self.load("question,answer\nWho?,Me\n", dry_run=False, default_topic="History")
        self.assertEqual(Question.objects.get().topic.name, "History")


class ImportAdminTests(TestCase):
    URL = "/admin/exams/question/import/"

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username="root", password="pass12345")
        self.student = User.objects.create_user(username="stu", password="pass12345", role="STUDENT")
        self.course = Course.objects.create(code="CSC315", title="Database Systems", lecturer=self.admin)

    def post(self, action):
        upload = SimpleUploadedFile("q.csv", b"question,answer\nWho?,Me\n", content_type="text/csv")
        return self.client.post(self.URL, {"course": self.course.id, "file": upload, "action": action})

    def test_page_opens_for_admin(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.URL), "Check file")
        self.assertContains(self.client.get("/admin/exams/question/"), "Import from file")

    def test_check_then_import(self):
        self.client.force_login(self.admin)
        self.assertContains(self.post("check"), "nothing was saved")
        self.assertEqual(Question.objects.count(), 0)
        self.assertContains(self.post("import"), "Import finished")
        self.assertEqual(Question.objects.count(), 1)

    def test_students_cannot_use_it(self):
        self.client.force_login(self.student)
        self.assertNotEqual(self.client.get(self.URL).status_code, 200)
