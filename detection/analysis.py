"""Server-side checks that run once, when an attempt is submitted.

Rule 1 - FAST_ANSWER: a *correct* answer was given faster than a person could
read the question and its options (about 300 words per minute, minimum 2
seconds). Fast wrong answers are ignored: those look like guessing, not like
copied answers. Each flag is a hint for the lecturer, never a verdict.
"""
import re

from .models import FlagEvent

WORDS_PER_SECOND = 5   # roughly 300 words a minute, faster than comfortable reading
MIN_SECONDS = 2


def minimum_reading_seconds(question):
    words = len(re.findall(r"\w+", question.text))
    for choice in question.choices.all():
        words += len(re.findall(r"\w+", choice.text))
    return max(MIN_SECONDS, words / WORDS_PER_SECOND)


def analyze_attempt(attempt):
    """Create FAST_ANSWER flags for the attempt. Safe to run more than once."""
    answers = list(
        attempt.answers.select_related("question").prefetch_related("question__choices")
    )
    if not any(a.time_spent_seconds for a in answers):
        return 0  # no timing was recorded, so there is nothing to judge

    attempt.flags.filter(event_type=FlagEvent.EventType.FAST_ANSWER).delete()
    flags = []
    for answer in answers:
        if not answer.is_correct:
            continue
        needed = minimum_reading_seconds(answer.question)
        if answer.time_spent_seconds < needed:
            flags.append(FlagEvent(
                attempt=attempt,
                event_type=FlagEvent.EventType.FAST_ANSWER,
                detail={
                    "question_id": answer.question_id,
                    "seconds": answer.time_spent_seconds,
                    "minimum_expected": round(needed, 1),
                },
            ))
    FlagEvent.objects.bulk_create(flags)
    return len(flags)
