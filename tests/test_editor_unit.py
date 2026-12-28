import pytest

from lib.edu.editor import editor_fields, selections


@pytest.mark.parametrize("kind,extra", [
    ("lesson", {"estimated_minutes": "60"}),
    ("lesson", {"content": "  "}),
    ("lesson", {"module_id": "0"}),
    ("module", {"module_order": "-1"}),
    ("module", {"difficulty": "expert"}),
    ("course", {"credits": "nan"}),
    ("course", {"estimated_hours": "3.5"}),
    ("course", {"title": "x" * 101}),
])
def test_invalid_editor_fields(kind, extra):
    base = dict(title="Topic", module_id="1", course_id="2", content="Lesson")
    with pytest.raises(ValueError):
        editor_fields(kind, {**base, **extra})


def test_selection_ids_are_distinct_and_positive():
    assert selections(["2", "2", "1"]) == [2, 1]
    with pytest.raises(ValueError):
        selections(["1", "0"])


def test_publish_is_explicit_and_save_preserves_current_status():
    data = dict(title=" Topic ", course_id="3", tags="one, , two")
    fields = editor_fields("module", data)
    assert fields["tags"] == ["one", "two"] and fields["title"] == "Topic"
    assert "published" not in fields
    assert editor_fields("module", {**data, "action": "publish"})["published"] is True
