import json
import logging
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Attempt, AttemptQuestion, Exam, Question
from .services import (
    GRACE_SECONDS, InsufficientQuestionsError, attempt_deadline,
    finalize_attempt, generate_paper, save_answer,
)

logger = logging.getLogger(__name__)


def student_required(view_func):
    """Only logged-in students may use these pages; staff go to the admin."""
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_student:
            if request.user.is_lecturer:
                return redirect("lecturer_dashboard")
            return redirect("admin:index")
        return view_func(request, *args, **kwargs)
    return wrapper


def _own_attempt(request, attempt_id):
    return get_object_or_404(
        Attempt.objects.select_related("exam__course"),
        id=attempt_id, student=request.user,
    )


def home(request):
    return redirect("dashboard")


@student_required
def dashboard(request):
    now = timezone.now()
    exams = (
        Exam.objects.filter(course__students=request.user, is_published=True)
        .select_related("course").order_by("start_time")
    )
    attempts = {a.exam_id: a for a in Attempt.objects.filter(student=request.user).select_related("exam")}

    rows = []
    for exam in exams:
        attempt = attempts.get(exam.id)
        if attempt and attempt.submitted_at:
            state = "submitted"
        elif attempt:
            if now >= attempt_deadline(attempt):
                finalize_attempt(attempt)  # abandoned attempt: grade what was saved
                state = "submitted"
            else:
                state = "in_progress"
        elif now < exam.start_time:
            state = "upcoming"
        elif now > exam.end_time:
            state = "closed"
        else:
            state = "open"
        rows.append({"exam": exam, "attempt": attempt, "state": state})
    return render(request, "exams/dashboard.html", {"rows": rows})


@student_required
@require_POST
def start_exam(request, exam_id):
    exam = get_object_or_404(Exam, id=exam_id, is_published=True, course__students=request.user)
    existing = Attempt.objects.filter(exam=exam, student=request.user).first()

    if existing is None and not (exam.start_time <= timezone.now() <= exam.end_time):
        messages.error(request, "This exam is not open right now.")
        return redirect("dashboard")

    attempt, created = Attempt.objects.get_or_create(exam=exam, student=request.user)
    if created:
        try:
            generate_paper(attempt)
        except InsufficientQuestionsError as exc:
            logger.warning("Could not build paper for exam %s: %s", exam.id, exc)
            attempt.delete()
            messages.error(
                request,
                "This exam cannot be started yet because its question bank is incomplete. "
                "Please tell your lecturer.",
            )
            return redirect("dashboard")

    if attempt.submitted_at:
        return redirect("result", attempt_id=attempt.id)
    return redirect("take_exam", attempt_id=attempt.id)


@student_required
def take_exam(request, attempt_id):
    attempt = _own_attempt(request, attempt_id)
    if attempt.submitted_at:
        return redirect("result", attempt_id=attempt.id)

    now = timezone.now()
    deadline = attempt_deadline(attempt)
    if now >= deadline:
        finalize_attempt(attempt)
        return redirect("result", attempt_id=attempt.id)

    answers = {
        a.question_id: a
        for a in attempt.answers.prefetch_related("selected_choices")
    }
    rows = []
    items = attempt.items.select_related("question").prefetch_related("question__choices")
    for item in items:
        question = item.question
        by_id = {c.id: c for c in question.choices.all()}
        options = [by_id[i] for i in item.option_order if i in by_id]
        answer = answers.get(question.id)
        rows.append({
            "number": item.position,
            "question": question,
            "options": options,
            "selected_ids": {c.id for c in answer.selected_choices.all()} if answer else set(),
            "text": answer.text_answer if answer else "",
        })

    return render(request, "exams/take_exam.html", {
        "attempt": attempt,
        "exam": attempt.exam,
        "rows": rows,
        "remaining_seconds": int((deadline - now).total_seconds()),
    })


@student_required
@require_POST
def save_answer_view(request, attempt_id):
    """Autosave: the exam page posts one answer here whenever it changes."""
    attempt = _own_attempt(request, attempt_id)
    cutoff = attempt_deadline(attempt) + timedelta(seconds=GRACE_SECONDS)
    if attempt.submitted_at or timezone.now() > cutoff:
        return JsonResponse({"ok": False, "error": "closed"}, status=403)

    try:
        data = json.loads(request.body)
        item = attempt.items.select_related("question").get(question_id=int(data["question_id"]))
        save_answer(
            attempt, item.question,
            choice_ids=data.get("choice_ids"), text=data.get("text", ""),
        )
    except (ValueError, KeyError, TypeError, AttributeError, AttemptQuestion.DoesNotExist):
        return JsonResponse({"ok": False, "error": "invalid"}, status=400)
    return JsonResponse({"ok": True})


@student_required
@require_POST
def submit_exam(request, attempt_id):
    attempt = _own_attempt(request, attempt_id)
    if attempt.submitted_at is None:
        cutoff = attempt_deadline(attempt) + timedelta(seconds=GRACE_SECONDS)
        if timezone.now() <= cutoff:
            # The form carries every answer, so nothing is lost if an autosave failed.
            for item in attempt.items.select_related("question"):
                question = item.question
                key = f"q_{question.id}"
                if key not in request.POST:
                    continue
                try:
                    if question.question_type == Question.Type.SHORT:
                        save_answer(attempt, question, text=request.POST.get(key, ""))
                    else:
                        save_answer(attempt, question, choice_ids=request.POST.getlist(key))
                except ValueError:
                    continue
        finalize_attempt(attempt)
    return redirect("result", attempt_id=attempt.id)


@student_required
def result(request, attempt_id):
    attempt = _own_attempt(request, attempt_id)
    if attempt.submitted_at is None:
        return redirect("take_exam", attempt_id=attempt.id)

    total_marks = attempt.items.aggregate(total=Sum("question__marks"))["total"] or 0
    score = attempt.score or 0
    return render(request, "exams/result.html", {
        "attempt": attempt,
        "exam": attempt.exam,
        "score": score,
        "total_marks": total_marks,
        "percentage": round(float(score) / total_marks * 100, 1) if total_marks else 0,
        "correct_count": attempt.answers.filter(is_correct=True).count(),
        "question_count": attempt.items.count(),
    })
