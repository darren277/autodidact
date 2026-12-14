from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from lib.edu.dashboard import completion_stats, dashboard_data, recommended_lesson, time_ago


NOW = datetime(2026, 4, 1, 12)


def progress(key, percent, age=0, module_id=1):
    module = SimpleNamespace(id=module_id, title="Geology") if module_id else None
    lesson = SimpleNamespace(id=key, title=f"Lesson {key}", module_id=module_id, module=module)
    accessed = NOW - timedelta(minutes=age)
    return SimpleNamespace(lesson_id=key, lesson=lesson, percentage_completed=percent,
                           is_completed=percent == 100, time_spent_minutes=10,
                           updated_at=accessed, last_accessed=accessed)


def test_empty_dashboard():
    assert dashboard_data([], None, now=NOW) == {
        "progress_summary": {"total_lessons": 0, "completed_lessons": 0, "completion_percentage": 0},
        "achievements": {"modules_completed": 0, "quizzes_passed": 0},
        "next_session": None, "cards_due": 0, "recent_activity": [],
    }


def test_stats_use_tracked_lessons_and_truncate_fractional_percent():
    rows = [progress(1, 100), progress(2, 60), progress(3, 0)]
    rows[2].time_spent_minutes = None
    assert completion_stats(rows) == {
        "total_lessons": 3, "completed_lessons": 1, "completion_percentage": 33, "total_time_spent": 20,
    }


def test_resume_most_recent_partial_before_querying_new_lessons():
    rows = [progress(1, 100), progress(2, 30, 5), progress(3, 90, 10), progress(4, 0)]
    fallback = Mock()
    assert recommended_lesson(rows, fallback) is rows[1].lesson
    fallback.assert_not_called()


def test_unstarted_fallback_excludes_all_records_and_can_return_none():
    fallback = Mock(return_value=None)
    assert recommended_lesson([progress(1, 0), progress(2, 100)], fallback) is None
    fallback.assert_called_once_with([1, 2])


@pytest.mark.parametrize("seconds,label", [
    (-1, "0 minutes"), (59, "0 minutes"), (60, "1 minute"), (3599, "59 minutes"),
    (3600, "1 hour"), (7200, "2 hours"), (86400, "1 day"), (172800, "2 days"),
])
def test_elapsed_labels(seconds, label):
    assert time_ago(NOW - timedelta(seconds=seconds), NOW) == label + " ago"


def test_dashboard_activity_order_limit_and_unique_module_counts():
    rows = [progress(i, 100 if i < 3 else 50, age=i) for i in reversed(range(12))]
    data = dashboard_data(rows, rows[0].lesson, now=NOW, quizzes_passed=4, cards_due=9)
    assert data["achievements"] == {"modules_completed": 1, "quizzes_passed": 4}
    assert data["cards_due"] == 9
    assert data["next_session"] == dict(lesson_title="Lesson 11", module_title="Geology",
                                        last_accessed=rows[0].last_accessed, lesson_id=11, module_id=1)
    activity = data["recent_activity"]
    assert [a["lesson_title"] for a in activity] == [f"Lesson {i}" for i in range(10)]
    assert activity[0]["type"] == "Lesson Completed"
    assert activity[-1]["type"] == "Progress Updated"


def test_unstarted_lesson_without_module():
    lesson = progress(42, 0, module_id=None).lesson
    data = dashboard_data([], lesson, now=NOW)
    assert data["next_session"]["module_title"] == "Unknown Module"
    assert data["next_session"]["module_id"] is data["next_session"]["last_accessed"] is None
