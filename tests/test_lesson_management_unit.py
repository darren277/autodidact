from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from lib.edu.lesson_management import apply_progress, lesson_fields, progress_fields


LESSON = dict(title="Gravity", module_id="17", content="  Markdown\n  with indentation")
NOW = datetime(2026, 3, 1)


def test_lesson_fields_preserve_markdown_and_ignore_unmanaged_values():
    data = LESSON | dict(start_date="2026-03-01", end_date="2026-03-02T12:30:00Z", instructor_id=8)
    expected = LESSON | {"module_id": 17}
    assert lesson_fields(data, creating=False) == expected
    assert lesson_fields(data, creating=True) == expected | {
        "start_date": NOW, "end_date": datetime(2026, 3, 2, 12, 30, tzinfo=timezone.utc)}
    assert data["module_id"] == "17"


@pytest.mark.parametrize("change", [
    {"title": " "}, {"title": "a" * 101}, {"content": []}, {"content": 2},
    {"module_id": True}, {"module_id": -1}, {"module_id": "bad"},
    {"start_date": "someday"}, {"end_date": 42},
])
def test_invalid_lesson(change):
    with pytest.raises(ValueError):
        lesson_fields(LESSON | change, creating=True)


def test_incomplete_edit_names_all_missing_fields():
    with pytest.raises(ValueError, match="title, module_id"):
        lesson_fields({"content": "Only"}, creating=False)
    with pytest.raises(ValueError, match="Missing required fields"):
        lesson_fields([], creating=True)


def test_progress_defaults_and_explicit_minutes():
    assert progress_fields({"lesson_id": "8"}, completing=True) == (8, 100, None)
    assert progress_fields({"lesson_id": 8}, completing=False) == (8, 0, None)
    data = dict(lesson_id=8, percentage=65, time_spent_minutes=0)
    assert progress_fields(data, completing=False) == (8, 65, 0)


@pytest.mark.parametrize("value", [-1, 101, True, None, "60", float("nan")])
def test_both_endpoints_require_valid_percentage(value):
    for completing in (True, False):
        with pytest.raises(ValueError, match="Percentage"):
            progress_fields({"lesson_id": 1, "percentage": value}, completing=completing)


@pytest.mark.parametrize("data", [None, {}, {"percentage": 12}, {"lesson_id": "oops"},
                                  {"lesson_id": 1, "time_spent_minutes": -1},
                                  {"lesson_id": 1, "time_spent_minutes": 1.2}])
def test_reject_invalid_progress(data):
    with pytest.raises(ValueError):
        progress_fields(data, completing=False)


def test_partial_completion_and_later_access():
    record = SimpleNamespace(is_completed=False, time_spent_minutes=8, completion_date=None)
    apply_progress(record, 40, now=NOW)
    assert not record.is_completed and record.time_spent_minutes == 8
    apply_progress(record, 100, now=NOW, minutes=12)
    assert record.is_completed and record.completion_date == NOW
    assert record.time_spent_minutes == 12
    later = NOW + timedelta(hours=1)
    apply_progress(record, 20, now=later, minutes=0)
    assert record.last_accessed == later and record.time_spent_minutes == 0
    assert record.is_completed and record.completion_date == NOW


def test_explicit_completion_and_model_bounds():
    record = SimpleNamespace(is_completed=False)
    apply_progress(record, -1, now=NOW)
    assert record.percentage_completed == 0 and not record.is_completed
    apply_progress(record, 85, now=NOW, completing=True)
    assert record.is_completed and record.percentage_completed == 85
    apply_progress(record, 110, now=NOW)
    assert record.percentage_completed == 100
