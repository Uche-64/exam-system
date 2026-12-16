"""JSON API for the student exam app (React).

The same rules as the template views apply: the server owns the clock, a
student only ever sees their own attempt, and correct answers are never sent
to the browser.
"""
import logging
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Attempt, AttemptQuestion, Exam, Question
from .services import (
    GRACE_SECONDS, InsufficientQuestionsError, attempt_deadline,
    finalize_attempt, generate_paper, save_answer,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- helpers

class IsStudent(BasePermission):
    message = "This area is for students only."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_student)


def user_payload(user):
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.get_full_name() or user.username,
        "matric_number": user.matric_number,
        "role": user.role,
    }


def _own_attempt(request, attempt_id):
    return get_object_or_404(
        Attempt.objects.select_related("exam__course"),
        id=attempt_id, student=request.user,
    )


def _accepting_answers(attempt):
    cutoff = attempt_deadline(attempt) + timedelta(seconds=GRACE_SECONDS)
    return attempt.submitted_at is None and timezone.now() <= cutoff


def _store(attempt, question, data):
    """Save one answer given a dict like {"choice_ids": [..], "text": ".."}."""
    time_spent = data.get("time_spent")
    if question.question_type == Question.Type.SHORT:
        save_answer(attempt, question, text=data.get("text", ""), time_spent=time_spent)
    else:
        save_answer(attempt, question, choice_ids=data.get("choice_ids") or [], time_spent=time_spent)


def _exam_state(exam, attempt, now):
    if attempt and attempt.submitted_at:
        return "submitted"
    if attempt:
        if now >= attempt_deadline(attempt):
            finalize_attempt(attempt)  # abandoned attempt: grade what was saved
            return "submitted"
        return "in_progress"
    if now < exam.start_time:
        return "upcoming"
    if now > exam.end_time:
        return "closed"
    return "open"


def _result_payload(attempt):
    total_marks = attempt.items.aggregate(total=Sum("question__marks"))["total"] or 0
    score = float(attempt.score or 0)
    return {
        "attempt_id": attempt.id,
        "exam_title": attempt.exam.title,
        "course_code": attempt.exam.course.code,
        "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "score": score,
        "total_marks": total_marks,
        "percentage": round(score / total_marks * 100, 1) if total_marks else 0,
        "correct_count": attempt.answers.filter(is_correct=True).count(),
        "question_count": attempt.items.count(),
    }


# ---------------------------------------------------------------- auth

@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """The React app calls this once so the browser receives the CSRF cookie."""
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"detail": "CSRF cookie set."})


class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        SessionAuthentication().enforce_csrf(request)
        user = authenticate(
            request,
            username=str(request.data.get("username", "")),
            password=str(request.data.get("password", "")),
        )
        if user is None or not user.is_active:
            return Response({"detail": "Wrong username or password."}, status=400)
        if not user.is_student:
            return Response(
                {"detail": "This app is for students. Staff should use the admin site."},
                status=403,
            )
        login(request, user)
        return Response(user_payload(user))


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response(status=204)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(user_payload(request.user))


# ---------------------------------------------------------------- exams

@method_decorator(never_cache, name="dispatch")
class ExamListView(APIView):
    permission_classes = [IsStudent]

    def get(self, request):
        now = timezone.now()
        exams = (
            Exam.objects.filter(course__students=request.user, is_published=True)
            .select_related("course").order_by("start_time")
        )
        attempts = {
            a.exam_id: a
            for a in Attempt.objects.filter(student=request.user).select_related("exam")
        }
        data = []
        for exam in exams:
            attempt = attempts.get(exam.id)
            state = _exam_state(exam, attempt, now)
            data.append({
                "id": exam.id,
                "title": exam.title,
                "course_code": exam.course.code,
                "course_title": exam.course.title,
                "start_time": exam.start_time.isoformat(),
                "end_time": exam.end_time.isoformat(),
                "duration_minutes": exam.duration_minutes,
                "total_questions": exam.total_questions(),
                "state": state,
                "attempt_id": attempt.id if attempt else None,
                "camera_mode": exam.camera_mode,
            })
        return Response(data)


@method_decorator(never_cache, name="dispatch")
class CoursesView(APIView):
    """The courses the student is enrolled in, so the app can explain an empty exam list."""
    permission_classes = [IsStudent]

    def get(self, request):
        return Response([{"code": c.code, "title": c.title} for c in request.user.courses_enrolled.order_by("code")])


class StartExamView(APIView):
    permission_classes = [IsStudent]

    def post(self, request, exam_id):
        exam = get_object_or_404(
            Exam, id=exam_id, is_published=True, course__students=request.user,
        )
        existing = Attempt.objects.filter(exam=exam, student=request.user).first()
        if existing is None and not (exam.start_time <= timezone.now() <= exam.end_time):
            return Response({"detail": "This exam is not open right now."}, status=400)

        attempt, created = Attempt.objects.get_or_create(exam=exam, student=request.user)
        if created:
            try:
                generate_paper(attempt)
            except InsufficientQuestionsError as exc:
                logger.warning("Could not build paper for exam %s: %s", exam.id, exc)
                attempt.delete()
                return Response(
                    {"detail": "This exam cannot be started yet because its question "
                               "bank is incomplete. Please tell your lecturer."},
                    status=400,
                )
        return Response({"attempt_id": attempt.id, "submitted": attempt.submitted_at is not None})


# ---------------------------------------------------------------- attempts

class AttemptView(APIView):
    """The student's personal paper plus their saved answers and time left."""
    permission_classes = [IsStudent]

    def get(self, request, attempt_id):
        attempt = _own_attempt(request, attempt_id)
        if attempt.submitted_at is None and timezone.now() >= attempt_deadline(attempt):
            finalize_attempt(attempt)
        if attempt.submitted_at is not None:
            return Response({"submitted": True, "attempt_id": attempt.id})

        now = timezone.now()
        answers = {
            a.question_id: a
            for a in attempt.answers.prefetch_related("selected_choices")
        }
        questions = []
        items = attempt.items.select_related("question").prefetch_related("question__choices")
        for item in items:
            question = item.question
            by_id = {c.id: c for c in question.choices.all()}
            answer = answers.get(question.id)
            questions.append({
                "id": question.id,
                "number": item.position,
                "type": question.question_type,
                "text": question.text,
                "marks": question.marks,
                "options": [
                    {"id": by_id[i].id, "text": by_id[i].text}
                    for i in item.option_order if i in by_id
                ],
                "selected_ids": sorted(c.id for c in answer.selected_choices.all()) if answer else [],
                "text_answer": answer.text_answer if answer else "",
            })

        return Response({
            "submitted": False,
            "attempt_id": attempt.id,
            "camera_mode": attempt.exam.camera_mode,
            "exam": {"title": attempt.exam.title, "course_code": attempt.exam.course.code},
            "remaining_seconds": max(0, int((attempt_deadline(attempt) - now).total_seconds())),
            "questions": questions,
        })


class AnswerView(APIView):
    """Autosave one answer: {"question_id": 5, "choice_ids": [12], "text": ""}."""
    permission_classes = [IsStudent]

    def post(self, request, attempt_id):
        attempt = _own_attempt(request, attempt_id)
        if not _accepting_answers(attempt):
            return Response({"ok": False, "error": "closed"}, status=403)
        try:
            data = request.data
            item = attempt.items.select_related("question").get(question_id=int(data["question_id"]))
            _store(attempt, item.question, data)
        except (ValueError, TypeError, KeyError, AttributeError, AttemptQuestion.DoesNotExist):
            return Response({"ok": False, "error": "invalid"}, status=400)
        return Response({"ok": True})


class SubmitView(APIView):
    """Submit and grade. Optionally carries every answer so nothing is lost
    if an autosave failed: {"answers": [{"question_id": 5, "choice_ids": [12]}, ...]}."""
    permission_classes = [IsStudent]

    def post(self, request, attempt_id):
        attempt = _own_attempt(request, attempt_id)
        if attempt.submitted_at is None:
            if _accepting_answers(attempt):
                entries = request.data.get("answers") or []
                if isinstance(entries, list):
                    paper = {i.question_id: i.question for i in attempt.items.select_related("question")}
                    for entry in entries:
                        try:
                            _store(attempt, paper[int(entry["question_id"])], entry)
                        except (ValueError, TypeError, KeyError, AttributeError):
                            continue
            finalize_attempt(attempt)
        return Response(_result_payload(attempt))


class ResultView(APIView):
    permission_classes = [IsStudent]

    def get(self, request, attempt_id):
        attempt = _own_attempt(request, attempt_id)
        if attempt.submitted_at is None:
            return Response({"detail": "This attempt has not been submitted yet."}, status=409)
        return Response(_result_payload(attempt))
