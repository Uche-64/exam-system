import logging
import random
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Answer, Attempt, AttemptQuestion, Question

logger = logging.getLogger(__name__)

# Answers sent up to this long after the deadline are still accepted, so the
# automatic submit at 00:00 does not lose the student's last answers.
GRACE_SECONDS = 30


class InsufficientQuestionsError(Exception):
    """The question bank cannot satisfy a blueprint rule."""


# ---------------------------------------------------------------- paper

def generate_paper(attempt):
    """Build one student's personal paper from the exam blueprint.

    For each blueprint rule, pick random active questions from the course's
    bank (matching topic and, if set, difficulty). Questions are then shuffled
    (if the exam asks for it) and each MCQ/MULTI question gets its own random
    option order. The result is stored, so the student always sees the same
    paper if they reload the page.
    """
    existing = list(attempt.items.all())
    if existing:
        return existing

    exam = attempt.exam
    chosen_ids = []

    for rule in exam.blueprint.select_related("topic"):
        pool = Question.objects.filter(
            course=exam.course,
            topic=rule.topic,
            status=Question.Status.ACTIVE,
        ).exclude(id__in=chosen_ids)
        if rule.difficulty:
            pool = pool.filter(difficulty=rule.difficulty)

        pool_ids = list(pool.values_list("id", flat=True))
        if len(pool_ids) < rule.num_questions:
            raise InsufficientQuestionsError(
                f"Blueprint needs {rule.num_questions} question(s) for "
                f"'{rule.topic.name}' ({rule.difficulty or 'any difficulty'}) "
                f"but only {len(pool_ids)} are available."
            )
        chosen_ids.extend(random.sample(pool_ids, rule.num_questions))

    if exam.randomize_questions:
        random.shuffle(chosen_ids)

    questions = Question.objects.in_bulk(chosen_ids)
    items = []
    for position, question_id in enumerate(chosen_ids, start=1):
        question = questions[question_id]
        option_order = []
        if question.question_type != Question.Type.SHORT:
            option_order = list(question.choices.order_by("id").values_list("id", flat=True))
            # True/False keeps its natural order; other types shuffle if enabled.
            if exam.randomize_options and question.question_type != Question.Type.TF:
                random.shuffle(option_order)
        items.append(
            AttemptQuestion(
                attempt=attempt, question=question,
                position=position, option_order=option_order,
            )
        )

    with transaction.atomic():
        AttemptQuestion.objects.bulk_create(items)
    return list(attempt.items.all())


# ---------------------------------------------------------------- timing

def attempt_deadline(attempt):
    """The student's own deadline: start + duration, but never after the
    exam window closes."""
    by_duration = attempt.started_at + timedelta(minutes=attempt.exam.duration_minutes)
    return min(by_duration, attempt.exam.end_time)


# ---------------------------------------------------------------- answers

def save_answer(attempt, question, choice_ids=None, text="", time_spent=None):
    """Store (or overwrite) a student's answer to one question.
    time_spent is the seconds the student had the question on screen, as
    reported by the browser; the largest value seen is kept.
    Raises ValueError if the submitted data does not fit the question."""
    answer, _ = Answer.objects.get_or_create(attempt=attempt, question=question)
    if time_spent is not None:
        seconds = int(float(time_spent))
        answer.time_spent_seconds = max(answer.time_spent_seconds, min(max(seconds, 0), 86400))

    if question.question_type == Question.Type.SHORT:
        answer.text_answer = str(text)[:2000]
        answer.save()
        return answer

    ids = [int(c) for c in (choice_ids or [])]
    valid_ids = set(question.choices.values_list("id", flat=True))
    if not set(ids) <= valid_ids:
        raise ValueError("choice does not belong to this question")
    if question.question_type != Question.Type.MULTI and len(ids) > 1:
        raise ValueError("only one choice allowed for this question")

    answer.selected_choices.set(ids)
    answer.save()  # refreshes answered_at
    return answer


# ---------------------------------------------------------------- grading

def normalize_text(value):
    """Lower-case and collapse spaces so 'Query  language' matches 'query language'."""
    return " ".join(str(value).split()).casefold()


def _is_correct(question, answer):
    if question.question_type == Question.Type.SHORT:
        given = normalize_text(answer.text_answer)
        accepted = {normalize_text(a) for a in question.accepted_answers}
        return bool(given) and given in accepted

    correct_ids = {c.id for c in question.choices.all() if c.is_correct}
    selected_ids = {c.id for c in answer.selected_choices.all()}
    # All-or-nothing: the student must pick exactly the correct set.
    return bool(correct_ids) and selected_ids == correct_ids


def grade_attempt(attempt):
    """Mark every question on the paper and store the total score."""
    items = attempt.items.select_related("question").prefetch_related("question__choices")
    answers = {
        a.question_id: a
        for a in attempt.answers.prefetch_related("selected_choices")
    }

    total = Decimal("0")
    for item in items:
        question = item.question
        answer = answers.get(question.id)
        if answer is None:
            # Unanswered: record a zero so reports cover every question.
            Answer.objects.create(
                attempt=attempt, question=question, is_correct=False, marks_awarded=Decimal("0"),
            )
            continue
        correct = _is_correct(question, answer)
        answer.is_correct = correct
        answer.marks_awarded = Decimal(question.marks) if correct else Decimal("0")
        answer.save()
        total += answer.marks_awarded

    attempt.score = total
    attempt.submitted_at = timezone.now()
    attempt.save(update_fields=["score", "submitted_at"])
    return total


def finalize_attempt(attempt):
    """Submit and grade an attempt exactly once, even if called twice at the
    same moment (e.g. manual submit racing the timer)."""
    graded_now = False
    with transaction.atomic():
        locked = Attempt.objects.select_for_update().get(pk=attempt.pk)
        if locked.submitted_at is None:
            grade_attempt(locked)
            graded_now = True
    if graded_now:
        # Detection must never break grading, so it runs after the grade is saved.
        try:
            from detection.analysis import analyze_attempt
            analyze_attempt(locked)
        except Exception:
            logger.exception("Detection analysis failed for attempt %s", attempt.pk)
    attempt.refresh_from_db()
    return attempt
