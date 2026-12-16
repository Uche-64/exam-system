"""Turns a student's flags into a simple, explainable risk level.

Each flag type has a weight; the points add up; the total maps to a level.
This is a hint to help a lecturer decide where to look first. It is not
proof of cheating, and the numbers are meant to be tuned with pilot data.
"""

WEIGHTS = {
    "TAB_SWITCH": 2,
    "FULLSCREEN_EXIT": 1,
    "COPY_PASTE": 1,
    "FAST_ANSWER": 3,
    "NO_FACE": 2,
    "MULTIPLE_FACES": 3,
    "CAMERA_OFF": 2,
}

LABELS = {
    "TAB_SWITCH": "Tab or window switches",
    "FULLSCREEN_EXIT": "Fullscreen exits",
    "COPY_PASTE": "Copy/paste attempts",
    "FAST_ANSWER": "Fast correct answers",
    "NO_FACE": "No face seen",
    "MULTIPLE_FACES": "More than one face seen",
    "CAMERA_OFF": "Camera stopped or unavailable",
}

# Checked from the top: the first minimum the total reaches decides the level.
LEVELS = [(15, "High"), (6, "Medium"), (1, "Low")]


def risk_for(counts):
    """counts: {event_type: how many}. Returns points, level and a breakdown."""
    breakdown = []
    points = 0
    for event_type, weight in WEIGHTS.items():
        n = counts.get(event_type, 0)
        if n:
            breakdown.append({
                "label": LABELS[event_type], "count": n,
                "weight": weight, "points": n * weight,
            })
            points += n * weight
    level = "None"
    for minimum, name in LEVELS:
        if points >= minimum:
            level = name
            break
    return {"points": points, "level": level, "breakdown": breakdown}


def explanation():
    parts = [f"{LABELS[t].lower()} = {w} point{'s' if w != 1 else ''} each" for t, w in WEIGHTS.items()]
    levels = ", ".join(f"{name} from {minimum}" for minimum, name in reversed(LEVELS))
    return "; ".join(parts) + ". Levels: " + levels + " points."
