"""Lesson input and progress rules. Callers handle lookups, timestamps and commits."""
from datetime import datetime


def _positive_id(value, label):
    if isinstance(value, str) and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 0 < value <= 2147483647:
        raise ValueError(f"{label} ID must be a positive integer")
    return value


def lesson_fields(data, *, creating):
    """Validate before assigning any values. Creation also accepts optional dates."""
    if not isinstance(data, dict):
        raise ValueError("Missing required fields.")
    missing = [name for name in ("title", "content", "module_id") if not data.get(name)]
    if missing:
        if creating:
            raise ValueError("Missing required fields.")
        raise ValueError(f"Missing required fields: {', '.join(missing)}")
    if not all(isinstance(data[key], str) and data[key].strip() for key in ("title", "content")):
        raise ValueError("Title and content must be non-empty text.")
    if len(data["title"]) > 100:
        raise ValueError("Title must be at most 100 characters.")
    fields = {"title": data["title"], "content": data["content"],
              "module_id": _positive_id(data["module_id"], "Module")}
    if creating:
        for key in ("start_date", "end_date"):
            if data.get(key):
                try:
                    fields[key] = datetime.fromisoformat(data[key])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Invalid {key}.") from exc
    return fields


def progress_fields(data, *, completing):
    if not isinstance(data, dict) or not data:
        raise ValueError("No data provided")
    if not data.get("lesson_id"):
        raise ValueError("Lesson ID is required")
    percentage = data.get("percentage", 100 if completing else 0)
    if type(percentage) not in (int, float) or not 0 <= percentage <= 100:
        raise ValueError("Percentage must be a number between 0 and 100")
    minutes = None if completing else data.get("time_spent_minutes")
    if minutes is not None and (type(minutes) is not int or minutes < 0):
        raise ValueError("Time spent must be a non-negative whole number of minutes")
    return _positive_id(data["lesson_id"], "Lesson"), percentage, minutes


def apply_progress(record, percentage, *, now, minutes=None, completing=False):
    """Time is a cumulative total. A later partial update does not undo completion."""
    record.percentage_completed = max(0, min(100, percentage))
    record.last_accessed = now
    if minutes is not None:
        record.time_spent_minutes = minutes
    if completing or record.percentage_completed == 100:
        record.is_completed = True
        record.completion_date = now
