"""Lecturer pages: exam overview, results with flags, per-student detail, CSV."""
import csv
from collections import Counter
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.db.models import Avg, Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from detection.models import FlagEvent
from detection.risk import explanation, risk_for

from .models import Attempt, AttemptQuestion, Course, Exam, Question


def lecturer_required(view_func):
    """Lecturers and admins only. Students are sent back to their own dashboard."""
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not (user.is_superuser or user.role in ("LECTURER", "ADMIN")):
            return redirect("dashboard")
        return view_func(request, *args, **kwargs)
    return wrapper


def _courses(user):
    """Lecturers see their own courses; admins see all of them."""
    if user.is_superuser or user.role == "ADMIN":
        return Course.objects.all()
    return Course.objects.filter(lecturer=user)


def _exam_or_404(request, exam_id):
    return get_object_or_404(
        Exam.objects.select_related("course"),
        id=exam_id, course__in=_courses(request.user),
    )


def _safe(value):
    """Stop spreadsheet programs treating a text cell as a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _result_rows(exam):
    attempts = list(exam.attempts.select_related("student"))

    counts = {}
    flag_rows = (
        FlagEvent.objects.filter(attempt__exam=exam)
        .values("attempt_id", "event_type").annotate(n=Count("id")).order_by()
    )
    for row in flag_rows:
        counts.setdefault(row["attempt_id"], {})[row["event_type"]] = row["n"]

    totals = {
        row["attempt_id"]: row["total"]
        for row in AttemptQuestion.objects.filter(attempt__exam=exam)
        .values("attempt_id").annotate(total=Sum("question__marks")).order_by()
    }

    rows = []
    for attempt in attempts:
        c = counts.get(attempt.id, {})
        total = totals.get(attempt.id, 0)
        percentage = None
        if attempt.score is not None and total:
            percentage = round(float(attempt.score) / total * 100, 1)
        rows.append({
            "attempt": attempt,
            "student": attempt.student,
            "submitted": attempt.submitted_at is not None,
            "score": attempt.score,
            "total": total,
            "percentage": percentage,
            "tab": c.get("TAB_SWITCH", 0),
            "copy": c.get("COPY_PASTE", 0),
            "fullscreen": c.get("FULLSCREEN_EXIT", 0),
            "fast": c.get("FAST_ANSWER", 0),
            "camera": c.get("NO_FACE", 0) + c.get("MULTIPLE_FACES", 0) + c.get("CAMERA_OFF", 0),
            "risk": risk_for(c),
        })
    rows.sort(key=lambda r: (-r["risk"]["points"], r["student"].username.lower()))
    return rows


@lecturer_required
def dashboard(request):
    exams = list(
        Exam.objects.filter(course__in=_courses(request.user))
        .select_related("course")
        .annotate(
            attempt_count=Count("attempts", distinct=True),
            submitted_count=Count("attempts", filter=Q(attempts__submitted_at__isnull=False), distinct=True),
            avg_score=Avg("attempts__score", filter=Q(attempts__submitted_at__isnull=False)),
        )
        .order_by("-start_time")
    )
    flagged = {
        row["attempt__exam_id"]: row["n"]
        for row in FlagEvent.objects.filter(attempt__exam__in=exams)
        .values("attempt__exam_id").annotate(n=Count("attempt", distinct=True)).order_by()
    }
    rows = [{"exam": e, "flagged": flagged.get(e.id, 0)} for e in exams]
    return render(request, "lecturer/dashboard.html", {"rows": rows})


@lecturer_required
def exam_results(request, exam_id):
    exam = _exam_or_404(request, exam_id)
    rows = _result_rows(exam)
    done = [r for r in rows if r["submitted"] and r["percentage"] is not None]
    summary = {
        "attempts": len(rows),
        "submitted": sum(1 for r in rows if r["submitted"]),
        "average": round(sum(r["percentage"] for r in done) / len(done), 1) if done else None,
        "flagged": sum(1 for r in rows if r["risk"]["points"] > 0),
        "high": sum(1 for r in rows if r["risk"]["level"] == "High"),
    }
    not_started = exam.course.students.exclude(id__in=[r["student"].id for r in rows])
    return render(request, "lecturer/exam_results.html", {
        "exam": exam, "rows": rows, "summary": summary,
        "not_started": not_started, "risk_explanation": explanation(),
    })


@lecturer_required
def exam_csv(request, exam_id):
    exam = _exam_or_404(request, exam_id)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="exam_{exam.id}_results.csv"'
    writer = csv.writer(response)
    writer.writerow([
        "username", "name", "matric_number", "status", "score", "total_marks", "percentage",
        "started_at", "submitted_at", "tab_switches", "copy_paste", "fullscreen_exits",
        "fast_answers", "camera_flags", "risk_points", "risk_level",
    ])
    for r in _result_rows(exam):
        student, attempt = r["student"], r["attempt"]
        writer.writerow([
            _safe(student.username), _safe(student.get_full_name()), _safe(student.matric_number),
            "Submitted" if r["submitted"] else "In progress",
            "" if r["score"] is None else r["score"], r["total"],
            "" if r["percentage"] is None else r["percentage"],
            attempt.started_at.isoformat(),
            attempt.submitted_at.isoformat() if attempt.submitted_at else "",
            r["tab"], r["copy"], r["fullscreen"], r["fast"], r["camera"],
            r["risk"]["points"], r["risk"]["level"],
        ])
    return response


def _offset(attempt, moment):
    seconds = max(0, int((moment - attempt.started_at).total_seconds()))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _describe(flag, question_texts):
    d = flag.detail if isinstance(flag.detail, dict) else {}
    if flag.event_type == "TAB_SWITCH":
        return "Switched to another tab" if d.get("reason") == "hidden" else "Left the exam window"
    if flag.event_type == "COPY_PASTE":
        return f"Tried to {d.get('action', 'copy or paste')} (blocked)"
    if flag.event_type == "FULLSCREEN_EXIT":
        return "Exited fullscreen"
    if flag.event_type == "FAST_ANSWER":
        text = question_texts.get(d.get("question_id"), "a question")
        return (
            f"Answered correctly in {d.get('seconds', '?')}s "
            f"(about {d.get('minimum_expected', '?')}s needed to read it): {text[:80]}"
        )
    if flag.event_type == "NO_FACE":
        return f"No face seen for {d.get('seconds', '?')}s"
    if flag.event_type == "MULTIPLE_FACES":
        return f"{d.get('faces', 'More than one')} faces seen for {d.get('seconds', '?')}s"
    if flag.event_type == "CAMERA_OFF":
        return f"Camera stopped or was not available ({d.get('reason', 'unknown')})"
    return ""


@lecturer_required
def attempt_detail(request, attempt_id):
    attempt = get_object_or_404(
        Attempt.objects.select_related("exam__course", "student"),
        id=attempt_id, exam__course__in=_courses(request.user),
    )
    flags = list(attempt.flags.all())
    risk = risk_for(Counter(f.event_type for f in flags))

    fast_ids = [
        f.detail.get("question_id") for f in flags
        if f.event_type == "FAST_ANSWER" and isinstance(f.detail, dict) and f.detail.get("question_id")
    ]
    question_texts = {q.id: q.text for q in Question.objects.filter(id__in=fast_ids)}
    timeline = [
        {"offset": _offset(attempt, f.created_at), "label": f.get_event_type_display(),
         "text": _describe(f, question_texts)}
        for f in flags
    ]

    answers = {a.question_id: a for a in attempt.answers.prefetch_related("selected_choices")}
    review = []
    items = attempt.items.select_related("question").prefetch_related("question__choices")
    for item in items:
        question = item.question
        answer = answers.get(question.id)
        if answer is None:
            given = "-"
        elif question.question_type == Question.Type.SHORT:
            given = answer.text_answer or "-"
        else:
            given = ", ".join(c.text for c in answer.selected_choices.all()) or "-"
        review.append({
            "number": item.position,
            "text": question.text,
            "given": given,
            "correct": answer.is_correct if answer else None,
            "marks": answer.marks_awarded if answer else None,
            "max": question.marks,
            "seconds": answer.time_spent_seconds if answer else 0,
        })

    return render(request, "lecturer/attempt_detail.html", {
        "attempt": attempt, "exam": attempt.exam, "student": attempt.student,
        "risk": risk, "timeline": timeline, "review": review,
        "risk_explanation": explanation(),
    })
