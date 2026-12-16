"""Reads question files (CSV or JSON) and loads them into a course's question bank.

It understands our own format (topic, type, difficulty, marks, question, option_a..option_d,
correct, explanation) and also common layouts found in public datasets: other column names
(for example Question / A / B / C / D / Answer / Category / Level), options held in one
column or list, and the correct answer given as a letter, an option number or the option text.
"""
import csv
import html
import io
import json
import re

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
MAX_SHORT_ANSWER = 100


class ImportProblem(Exception):
    """The file as a whole cannot be read."""


def _key(text):
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


ALIASES = {
    "question": ["question", "question_text", "text", "problem", "prompt", "q", "stem"],
    "topic": ["topic", "category", "subject", "chapter", "section", "tag", "topic_name"],
    "type": ["type", "question_type", "qtype", "kind", "format"],
    "difficulty": ["difficulty", "level", "difficulty_level", "complexity"],
    "marks": ["marks", "mark", "points", "weight"],
    "correct": ["correct", "answer", "correct_answer", "correct_option", "key", "answer_key", "right_answer", "ans"],
    "explanation": ["explanation", "solution", "rationale", "reason", "feedback"],
    "options": ["options", "choices", "answers", "alternatives"],
}
ALIAS_KEYS = {name: [_key(a) for a in names] for name, names in ALIASES.items()}
_OPT = re.compile(r"^(?:option|choice|opt|answer|ans)([a-f1-6])$")
_BARE = re.compile(r"^([a-f])$")
_TAGS = re.compile(r"</?(?:p|br|b|i|u|strong|em|span|div|ul|ol|li|sub|sup|code|pre|h[1-6])\b[^>]*>", re.I)
_TYPE_LOOKUP = {}
for _t, _words in {
    "MCQ": ["mcq", "multiplechoice", "single", "singlechoice", "choice"],
    "MULTI": ["multi", "multiple", "multipleresponse", "multiselect", "multipleanswer", "checkbox", "selectall"],
    "TF": ["tf", "truefalse", "boolean", "trueorfalse"],
    "SHORT": ["short", "shortanswer", "fillintheblank", "fillblank", "blank", "numerical", "numeric", "text", "open"],
}.items():
    for _w in _words:
        _TYPE_LOOKUP[_w] = _t
_DIFF = {
    "easy": "EASY", "beginner": "EASY", "basic": "EASY", "simple": "EASY", "low": "EASY", "1": "EASY",
    "medium": "MEDIUM", "intermediate": "MEDIUM", "moderate": "MEDIUM", "normal": "MEDIUM", "2": "MEDIUM",
    "hard": "HARD", "difficult": "HARD", "advanced": "HARD", "expert": "HARD", "high": "HARD", "3": "HARD",
}
_DEFAULT_MARKS = {"EASY": 1, "MEDIUM": 2, "HARD": 3}


def clean(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = re.sub(r"<br\s*/?>", "\n", str(value), flags=re.I)
    return html.unescape(_TAGS.sub("", text)).strip()


def _norm_text(value):
    return re.sub(r"\s+", " ", clean(value)).casefold()


def pick(low, name):
    for key in ALIAS_KEYS[name]:
        value = low.get(key)
        if value is not None and clean(value) != "":
            return value
    return None


def get_options(low):
    letters = {}
    for key, value in low.items():
        match = _OPT.match(key) or _BARE.match(key)
        if match and clean(value):
            letter = match.group(1)
            letters["abcdef"[int(letter) - 1] if letter.isdigit() else letter] = clean(value)
    if letters:
        return [letters[l] for l in "abcdef" if l in letters]
    raw = pick(low, "options")
    if raw is None:
        return []
    if isinstance(raw, str) and raw.strip()[:1] in "[{":
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
    if isinstance(raw, dict):
        items = [raw[k] for k in sorted(raw)]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        text = str(raw)
        items = [text]
        for sep in ("\n", "|", ";"):
            if sep in text:
                items = text.split(sep)
                break
    items = [clean(x) for x in items if clean(x)]
    if items and all(re.match(r"^[A-Fa-f][\).:]\s+", x) for x in items):
        items = [re.sub(r"^[A-Fa-f][\).:]\s+", "", x) for x in items]
    return items


def resolve_correct(raw, options, base):
    """Works out which options are correct. Returns (indexes, used_number)."""
    used_number = False
    if isinstance(raw, (list, tuple)):
        tokens = [clean(x) for x in raw]
    else:
        whole = clean(raw)
        if not re.fullmatch(r"[A-Fa-f]", whole):
            for i, option in enumerate(options):
                if _norm_text(option) == _norm_text(whole):
                    return [i], False
        tokens = [t.strip() for t in re.split(r"[,;|]", whole) if t.strip()]
    found = []
    for token in tokens:
        index = None
        if re.fullmatch(r"[A-Fa-f]", token):
            index = "abcdef".index(token.lower())
        else:
            for i, option in enumerate(options):
                if _norm_text(option) == _norm_text(token):
                    index = i
                    break
            if index is None and re.fullmatch(r"\d+", token):
                index = int(token) - base
                used_number = True
        if index is None or not 0 <= index < len(options):
            raise ValueError(f"could not match the answer '{token[:40]}' to an option")
        found.append(index)
    if not found:
        raise ValueError("no correct answer found")
    return sorted(set(found)), used_number


def _tf_value(answer_text, options, base):
    a = answer_text.strip().lower()
    if a in ("true", "t"):
        return True
    if a in ("false", "f"):
        return False
    if len(options) >= 2:
        indexes, _ = resolve_correct(answer_text, options, base)
        if len(indexes) == 1:
            chosen = options[indexes[0]].strip().lower()
            if chosen in ("true", "t"):
                return True
            if chosen in ("false", "f"):
                return False
    raise ValueError("could not tell whether the answer is true or false")


def detect_base(rows):
    """Number answers: 0-based if any row uses 0, otherwise 1-based (1 = first option)."""
    for _, row in rows:
        low = {_key(k): v for k, v in row.items() if k is not None}
        if len(get_options(low)) < 2:
            continue
        raw = pick(low, "correct")
        if raw is None or isinstance(raw, (list, tuple, dict)):
            continue
        if "0" in [t.strip() for t in re.split(r"[,;|]", clean(raw))]:
            return 0
    return 1


def prepare_row(row, default_topic="", base=1):
    low = {_key(k): v for k, v in row.items() if k is not None}
    text = clean(pick(low, "question"))
    if not text:
        raise ValueError("no question text found")
    difficulty = _DIFF.get(clean(pick(low, "difficulty")).lower(), "MEDIUM")
    try:
        marks = max(1, min(100, int(float(clean(pick(low, "marks"))))))
    except ValueError:
        marks = _DEFAULT_MARKS[difficulty]
    topic = (clean(pick(low, "topic")) or default_topic.strip() or "General")[:100]
    options = get_options(low)
    raw = pick(low, "correct")
    if raw is None:
        raise ValueError("no correct answer found")
    answer_text = ", ".join(clean(x) for x in raw) if isinstance(raw, (list, tuple)) else clean(raw)
    declared = _TYPE_LOOKUP.get(_key(clean(pick(low, "type"))))
    used_number = False
    accepted = []
    if declared == "TF" or (not options and answer_text.lower() in ("true", "false", "t", "f")) \
            or {_norm_text(o) for o in options} == {"true", "false"}:
        value = _tf_value(answer_text, options, base)
        qtype, choices = "TF", [("True", value), ("False", not value)]
    elif len(options) >= 2 and declared != "SHORT":
        if len(options) > 6:
            raise ValueError("more than 6 options")
        if any(len(o) > 300 for o in options):
            raise ValueError("an option is longer than 300 characters")
        indexes, used_number = resolve_correct(raw, options, base)
        qtype = "MULTI" if len(indexes) > 1 or declared == "MULTI" else "MCQ"
        choices = [(o, i in indexes) for i, o in enumerate(options)]
    else:
        accepted = [a.strip() for a in answer_text.split("|") if a.strip()]
        if not accepted:
            raise ValueError("no correct answer found")
        if any(len(a) > MAX_SHORT_ANSWER for a in accepted):
            raise ValueError(f"the answer is longer than {MAX_SHORT_ANSWER} characters, so it cannot be marked automatically")
        qtype, choices = "SHORT", []
    return {
        "topic": topic, "type": qtype, "difficulty": difficulty, "marks": marks, "text": text,
        "explanation": clean(pick(low, "explanation")), "choices": choices, "accepted": accepted,
        "used_number": used_number,
    }


def rows_from_bytes(raw, filename):
    """Returns a list of (line_number, row_dict). Raises ImportProblem for an unusable file."""
    if len(raw) > MAX_BYTES:
        raise ImportProblem("The file is larger than 5 MB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    name = (filename or "").lower()
    if name.endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError:
            raise ImportProblem("This is not valid JSON.")
        if isinstance(data, dict):
            for key in ("questions", "data", "items", "results", "rows", "records"):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ImportProblem("The JSON must be a list of question objects.")
        rows = list(enumerate(data, start=1))
    elif name.endswith((".csv", ".tsv", ".txt")):
        header = text.splitlines()[0] if text.strip() else ""
        delimiter = max(",;\t", key=lambda d: header.count(d)) if any(d in header for d in ",;\t") else ","
        rows = list(enumerate(csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter), start=2))
    else:
        raise ImportProblem("Upload a .csv or .json file. For Excel files, use Save As > CSV first.")
    if not rows:
        raise ImportProblem("The file has no rows.")
    if len(rows) > MAX_ROWS:
        raise ImportProblem(f"The file has more than {MAX_ROWS} rows. Split it into smaller files.")
    return rows


def import_rows(rows, course, creator=None, default_topic="", dry_run=True):
    """Checks every row and, unless dry_run, saves the valid ones. Returns a summary dict."""
    from django.db import transaction
    from .models import Choice, Question, Topic

    base = detect_base(rows)
    existing = {_norm_text(t) for t in Question.objects.filter(course=course).values_list("text", flat=True)}
    prepared, errors, seen, duplicates = [], [], set(), 0
    for line, row in rows:
        try:
            item = prepare_row(row, default_topic, base)
        except ValueError as exc:
            errors.append((line, str(exc)))
            continue
        key = _norm_text(item["text"])
        if key in existing or key in seen:
            duplicates += 1
            continue
        seen.add(key)
        item["line"] = line
        prepared.append(item)

    warnings = []
    if any(i["used_number"] for i in prepared):
        warnings.append(
            f"Some answers were numbers. They were read as {base}-based "
            f"({'0' if base == 0 else '1'} = first option). Check the preview."
        )
    if prepared and all(i["difficulty"] == "MEDIUM" for i in prepared):
        warnings.append("No difficulty was found, so every question is Medium. Exam blueprints that ask for easy or hard questions will not find any.")

    created = 0
    if not dry_run and prepared:
        with transaction.atomic():
            topics = {}
            for item in prepared:
                if item["topic"] not in topics:
                    topics[item["topic"]] = Topic.objects.get_or_create(course=course, name=item["topic"])[0]
                question = Question.objects.create(
                    course=course, topic=topics[item["topic"]], question_type=item["type"], text=item["text"],
                    difficulty=item["difficulty"], marks=item["marks"], explanation=item["explanation"],
                    accepted_answers=item["accepted"], created_by=creator,
                )
                Choice.objects.bulk_create(
                    [Choice(question=question, text=t, is_correct=c) for t, c in item["choices"]]
                )
            created = len(prepared)

    preview = []
    for item in prepared[:8]:
        answer = " | ".join(item["accepted"]) if item["accepted"] else "; ".join(t for t, c in item["choices"] if c)
        preview.append({
            "line": item["line"], "type": item["type"], "difficulty": item["difficulty"], "topic": item["topic"],
            "text": item["text"][:110], "answer": answer[:80],
        })
    return {
        "dry_run": dry_run, "rows": len(rows), "valid": len(prepared), "created": created,
        "duplicates": duplicates, "errors": errors[:50], "error_count": len(errors),
        "warnings": warnings, "preview": preview,
    }
