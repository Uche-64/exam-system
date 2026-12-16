from django.conf import settings
from django.db import models


class Course(models.Model):
    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=200)
    lecturer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="courses_taught", limit_choices_to={"role": "LECTURER"},
    )
    students = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name="courses_enrolled",
        blank=True, limit_choices_to={"role": "STUDENT"},
    )

    def __str__(self):
        return f"{self.code} - {self.title}"


class Topic(models.Model):
    """A section of a course, e.g. 'SQL' or 'Normalization'."""
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="topics")
    name = models.CharField(max_length=100)

    class Meta:
        unique_together = ("course", "name")
        ordering = ["name"]

    def __str__(self):
        return f"{self.course.code}: {self.name}"


class Question(models.Model):
    """A question in a course's question bank (not tied to one exam)."""

    class Type(models.TextChoices):
        MCQ = "MCQ", "Multiple choice (one answer)"
        MULTI = "MULTI", "Multiple response (select all)"
        TF = "TF", "True / False"
        SHORT = "SHORT", "Short answer / fill in the blank"

    class Difficulty(models.TextChoices):
        EASY = "EASY", "Easy"
        MEDIUM = "MEDIUM", "Medium"
        HARD = "HARD", "Hard"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        ACTIVE = "ACTIVE", "Active"
        ARCHIVED = "ARCHIVED", "Archived"

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="questions")
    topic = models.ForeignKey(Topic, on_delete=models.PROTECT, related_name="questions")
    question_type = models.CharField(max_length=5, choices=Type.choices, default=Type.MCQ)
    text = models.TextField()
    difficulty = models.CharField(max_length=6, choices=Difficulty.choices, default=Difficulty.MEDIUM)
    marks = models.PositiveIntegerField(default=1)
    explanation = models.TextField(blank=True)
    # For SHORT questions: list of accepted answers, e.g. ["Normalization", "Normalisation"]
    accepted_answers = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="questions_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.text[:60]


class Choice(models.Model):
    """An option for MCQ, MULTI and TF questions."""
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="choices")
    text = models.CharField(max_length=300)
    is_correct = models.BooleanField(default=False)

    def __str__(self):
        return self.text


class Exam(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="exams")
    title = models.CharField(max_length=200)
    duration_minutes = models.PositiveIntegerField()
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    is_published = models.BooleanField(default=False)
    randomize_questions = models.BooleanField(default=True)
    randomize_options = models.BooleanField(default=True)

    class CameraMode(models.TextChoices):
        OFF = "OFF", "Off"
        OPTIONAL = "OPTIONAL", "Optional (student chooses)"
        REQUIRED = "REQUIRED", "Required"

    # Face check in the student's browser. Off by default.
    camera_mode = models.CharField(max_length=8, choices=CameraMode.choices, default=CameraMode.OFF)

    def total_questions(self):
        return sum(rule.num_questions for rule in self.blueprint.all())

    def __str__(self):
        return f"{self.title} ({self.course.code})"


class ExamBlueprintRule(models.Model):
    """One line of an exam blueprint, e.g. '5 easy SQL questions'.
    Leave difficulty empty to accept any difficulty for that topic."""
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="blueprint")
    topic = models.ForeignKey(Topic, on_delete=models.PROTECT)
    difficulty = models.CharField(
        max_length=6, choices=Question.Difficulty.choices, blank=True,
    )
    num_questions = models.PositiveIntegerField()

    def __str__(self):
        level = self.difficulty or "any difficulty"
        return f"{self.num_questions} x {self.topic.name} ({level})"


class Attempt(models.Model):
    """One student's sitting of one exam."""
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="attempts")
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attempts"
    )
    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    class Meta:
        unique_together = ("exam", "student")  # one attempt per student per exam

    def __str__(self):
        return f"{self.student} - {self.exam}"


class AttemptQuestion(models.Model):
    """A question on one student's personal paper, with that student's own
    question position and option order."""
    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="items")
    question = models.ForeignKey(Question, on_delete=models.PROTECT)
    position = models.PositiveIntegerField()
    option_order = models.JSONField(default=list, blank=True)  # list of Choice ids

    class Meta:
        unique_together = ("attempt", "question")
        ordering = ["position"]

    def __str__(self):
        return f"{self.attempt} - Q{self.position}"


class Answer(models.Model):
    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    selected_choices = models.ManyToManyField(Choice, blank=True)
    text_answer = models.TextField(blank=True)
    answered_at = models.DateTimeField(auto_now=True)
    time_spent_seconds = models.PositiveIntegerField(default=0)  # for timing-anomaly checks
    is_correct = models.BooleanField(null=True, blank=True)
    marks_awarded = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    class Meta:
        unique_together = ("attempt", "question")
