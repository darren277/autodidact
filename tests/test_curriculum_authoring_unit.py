"""Curriculum edits without a request context or database."""
from types import SimpleNamespace

import pytest

from lib.edu import authoring


@pytest.mark.parametrize("owner,published,teacher,visible,editable", [
    (7, False, True, True, True),
    (7, False, False, True, False),
    (8, False, True, False, False),
    (8, True, True, True, False),
    (None, False, True, True, True),
    (None, True, False, True, False),
])
def test_curriculum_permissions(owner, published, teacher, visible, editable):
    cur = SimpleNamespace(owner_id=owner, published=published)
    user = SimpleNamespace(id=7)
    assert authoring.can_view(cur, user) is visible
    assert authoring.can_edit(cur, user, teacher=teacher) is editable


def test_curriculum_fields_and_rejected_edit():
    cur = SimpleNamespace()
    authoring.update_curriculum(cur, title="  " + "A" * 210, description="   ", published=True)
    assert cur.title == "A" * 200 and cur.description is None and cur.published
    with pytest.raises(ValueError, match="needs a title"):
        authoring.update_curriculum(cur, title="  ", description="changed", published=False)
    assert cur.title == "A" * 200 and cur.description is None and cur.published


def test_course_positions_are_numeric_stable_and_unique():
    a, b, c, d, e = [SimpleNamespace(id=i, title=t)
                     for i, t in enumerate(["algebra", "Biology", "Design", "Art", "Chemistry"])]
    selected = [(b, "10"), (c, ""), (a, "10"), (d, "2"), (e, "invalid"), (b, "10")]
    assert authoring.ordered_courses(selected) == [d, a, b, e, c]
    assert authoring.ordered_courses([]) == []


def test_objective_normalization_and_prerequisite_edits():
    prior = SimpleNamespace(prerequisites=[])
    obj = SimpleNamespace(prerequisites=[prior])
    authoring.update_objective(obj, statement="  Explain\n  gravity ", blooms_level="Comprehension",
                               estimated_minutes=" 0 ", acceptance_criteria="  Example ", code="X" * 55)
    assert (obj.statement, obj.blooms_level, obj.estimated_minutes) == ("Explain gravity", "understand", 0)
    assert obj.acceptance_criteria == "Example" and obj.code == "X" * 50
    assert obj.prerequisites == [prior]
    authoring.update_objective(obj, statement="New", prerequisites=[])
    assert obj.prerequisites == []
    assert obj.estimated_minutes is obj.code is obj.acceptance_criteria is obj.blooms_level is None
    authoring.update_objective(obj, statement="New", prerequisites=[obj, prior, prior])
    assert obj.prerequisites == [prior]


@pytest.mark.parametrize("invalid", [
    {"statement": "  "}, {"blooms_level": "mystery"},
    {"estimated_minutes": "1.5"}, {"estimated_minutes": "-3"},
])
def test_invalid_objective_preserves_previous_fields(invalid):
    obj = SimpleNamespace(statement="Original", code="A")
    with pytest.raises(ValueError):
        authoring.update_objective(obj, **({"statement": "New"} | invalid))
    assert vars(obj) == {"statement": "Original", "code": "A"}


def test_cycle_restores_original_prerequisites_and_statement():
    original = SimpleNamespace(prerequisites=[])
    obj = SimpleNamespace(statement="Before", prerequisites=[original])
    middle = SimpleNamespace(prerequisites=[obj])
    dependent = SimpleNamespace(prerequisites=[middle])
    with pytest.raises(ValueError, match="circle"):
        authoring.update_objective(obj, statement="After", prerequisites=[dependent])
    assert obj.prerequisites == [original] and obj.statement == "Before"


@pytest.mark.parametrize("index,direction,orders", [
    (1, "up", [2, 1, 3]), (1, "down", [1, 3, 2]),
    (0, "up", [10, 20, 30]), (2, "down", [10, 20, 30]), (0, "unknown", [10, 20, 30]),
])
def test_move_objective_only_renumbers_after_valid_move(index, direction, orders):
    lesson = SimpleNamespace()
    lesson.objectives = [SimpleNamespace(order=n, lesson=lesson) for n in (10, 20, 30)]
    moved = authoring.move_objective(lesson.objectives[index], direction)
    assert moved == (orders != [10, 20, 30])
    assert [obj.order for obj in lesson.objectives] == orders
