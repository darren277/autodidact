"""Dashboard calculations over a learner's progress records."""
from datetime import datetime


def completion_stats(records):
    total = len(records)
    completed = sum(1 for p in records if p.is_completed)
    return {
        "total_lessons": total,
        "completed_lessons": completed,
        "completion_percentage": completed * 100 // total if total else 0,
        "total_time_spent": sum(p.time_spent_minutes or 0 for p in records),
    }


def recommended_lesson(records, first_unstarted):
    """Resume the newest partial lesson, querying for a new one only as a fallback."""
    partial = (p for p in records if not p.is_completed and (p.percentage_completed or 0) > 0)
    latest = max(partial, key=lambda p: p.last_accessed or datetime.min, default=None)
    if latest is not None:
        return latest.lesson
    return first_unstarted([p.lesson_id for p in records])


def time_ago(timestamp, now):
    seconds = max(0, int((now - timestamp).total_seconds()))
    for divisor, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= divisor or unit == "minute":
            count = seconds // divisor
            return f"{count} {unit}{'' if count == 1 else 's'} ago"


def dashboard_data(records, next_lesson, *, now, quizzes_passed=0, cards_due=0):
    summary = completion_stats(records)
    summary.pop("total_time_spent")
    next_session = None
    if next_lesson is not None:
        module = next_lesson.module
        progress = next((p for p in records if p.lesson_id == next_lesson.id), None)
        next_session = {
            "lesson_title": next_lesson.title,
            "module_title": module.title if module else "Unknown Module",
            "last_accessed": progress.last_accessed if progress else None,
            "lesson_id": next_lesson.id,
            "module_id": module.id if module else None,
        }

    # The dashboard counts each module with a completed lesson once.
    modules = {p.lesson.module_id for p in records
               if p.is_completed and p.lesson is not None and p.lesson.module_id is not None}
    recent = sorted((p for p in records if p.updated_at),
                    key=lambda p: p.updated_at, reverse=True)[:10]
    return {
        "progress_summary": summary,
        "next_session": next_session,
        "achievements": {"modules_completed": len(modules), "quizzes_passed": quizzes_passed},
        "cards_due": cards_due,
        "recent_activity": [{
            "type": "Lesson Completed" if p.is_completed else "Progress Updated",
            "lesson_title": p.lesson.title,
            "time_ago": time_ago(p.updated_at, now),
            "percentage": p.percentage_completed,
            "is_completed": p.is_completed,
        } for p in recent if p.lesson is not None],
    }
