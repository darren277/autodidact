"""Curriculum planning without a database or network."""
import json
from types import SimpleNamespace

import pytest

from lib.edu.graph import PrerequisiteCycleError
from lib.generation.client import GenerationError
from lib.generation.curriculum import draft_curriculum


def course(key, *requires):
    return SimpleNamespace(id=key, title=f"Course {key}", code=None,
                           description="Course summary", prerequisites=list(requires))


def test_order_through_external_courses_and_cycle():
    first = course(1)
    middle = course(2, first)
    last = course(3, middle)
    body = {"action": "sequence", "selected": [{"id": 3}, {"id": 1}]}
    plan = draft_curriculum(body, [last, middle, first])["courses"]
    assert [row["id"] for row in plan] == [1, 2, 3]
    assert [row["selected"] for row in plan] == [True, False, True]
    first.prerequisites.append(last)
    with pytest.raises(GenerationError, match="cycle") as error:
        draft_curriculum(body, [last, middle, first])
    assert isinstance(error.value.__cause__, PrerequisiteCycleError)


def test_omitted_selections_keep_form_order(monkeypatch):
    def suggest(task, prompt):
        assert task.schema["required"] == ["courses"]
        assert json.loads(prompt)["selected_in_order"] == [2, 1]
        return {"courses": [{"course_id": 3, "reason": "Start here."}]}

    monkeypatch.setattr("lib.generation.curriculum.generate_json", suggest)
    body = {"title": "Plan", "fields": ["courses"],
            "selected": [{"id": 1, "position": "5"}, {"id": 2, "position": "1"}]}
    plan = draft_curriculum(body, [course(1), course(2), course(3)])["courses"]
    assert [row["id"] for row in plan] == [3, 2, 1]
    assert [row["recommended"] for row in plan] == [True, False, False]


@pytest.mark.parametrize("ids", [[True], [99], [1, 1], ["1"]])
def test_reject_invalid_course_ids(monkeypatch, ids):
    monkeypatch.setattr("lib.generation.curriculum.generate_json", lambda *_: {
        "courses": [{"course_id": key, "reason": "Try it."} for key in ids]})
    with pytest.raises(GenerationError, match="recommendation"):
        draft_curriculum({"fields": ["courses"], "title": "Plan"}, [course(1)])


def test_description_only_excludes_unselected_catalog_content(monkeypatch):
    def suggest(task, prompt):
        assert task.schema["required"] == ["description"]
        assert json.loads(prompt)["catalog"] == []
        return {"description": "  An introduction. "}

    monkeypatch.setattr("lib.generation.curriculum.generate_json", suggest)
    body = {"title": "Plan", "fields": ["description"]}
    assert draft_curriculum(body, [course(1)]) == {"description": "An introduction."}
