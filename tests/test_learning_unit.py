"""Learning paths and objective generation without a database or model provider."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from lib.edu import blooms
from lib.edu.mastery import card_subjects
from lib.edu.progress import progress_for
from models import lessons


def course_tree():
    intro = lessons.Course(id=1, title="Intro")
    course = lessons.Course(id=2, title="Advanced", prerequisites=[intro])
    basic = lessons.Module(id=10, title="Basics", course=intro)
    first = lessons.Lesson(id=1, title="A", module=basic)
    practice = lessons.Module(id=20, title="Practice", course=course, prerequisites=[basic])
    last = lessons.Lesson(id=3, title="C", module=practice, order=2, prerequisites=[first])
    next_up = lessons.Lesson(id=2, title="B", module=practice, order=1)
    return intro, course, first, next_up, last


def test_all_blockers_and_external_prerequisites():
    intro, course, first, second, last = course_tree()
    progress = progress_for(None, [course])
    assert progress.learnable == []
    assert progress.course_state(course) == progress.lesson_state(last) == "locked"
    assert progress.blocked_by[last.id] == ["Lesson “A”", "Module “Basics”", "Course “Intro”"]
    assert progress.blocked_by[second.id] == ["Module “Basics”", "Course “Intro”"]
    assert progress_for(None, [intro, course]).learnable == [first]


def test_completed_prerequisites_unlock_lessons_in_display_order(monkeypatch):
    intro, course, first, second, last = course_tree()
    records = Mock()
    records.query.with_entities.return_value.filter.return_value = [(first.id,)]
    monkeypatch.setattr(lessons, "UserProgress", records)
    progress = progress_for(SimpleNamespace(id=7), [course])
    assert progress.course_state(intro) == progress.lesson_state(first) == "done"
    assert progress.course_state(course) == progress.lesson_state(second) == "open"
    assert progress.course_counts(intro) == (1, 1)
    assert progress.course_counts(course) == (0, 2)
    assert progress.learnable == [second, last]


def test_empty_module_does_not_complete_empty_course():
    empty = lessons.Module(id=10)
    course = lessons.Course(id=11, modules=[empty])
    progress = progress_for(None, [course])
    assert empty.id in progress.done_modules
    assert progress.course_state(course) == "open"
    assert progress.course_counts(course) == (0, 0)


@pytest.mark.parametrize("objective,lesson,module,override,expected", [
    (100, 2, 30, None, ("A", 1)),
    (999, 2, 30, None, ("B", 2)),
    (None, None, 30, None, ("C", 3)),
    (100, 2, 30, "Custom", ("Custom", 1)),
    (None, None, None, None, (None, None)),
])
def test_subject_and_course_precedence(objective, lesson, module, override, expected):
    card = SimpleNamespace(id=4, deck_id=5, objective_id=objective)
    deck = SimpleNamespace(lesson_id=lesson, module_id=module, subject_code=override)
    courses = {i: {"subject_code": code} for i, code in enumerate("ABC", 1)}
    assert card_subjects([card], {5: deck}, {1: 10, 2: 20}, {10: 1, 20: 2, 30: 3},
                         courses, {100: 1}) == {4: expected}


@pytest.mark.parametrize("stage", ["Knowledge", "Comprehension", "Application",
                                   "Analysis", "Synthesis", "Evaluation"])
def test_objectives_alternate_action_and_deliverable(monkeypatch, stage):
    post = Mock()
    post.return_value.json.side_effect = [{"lo": "First"}, {"lo": "Second"}]
    monkeypatch.setattr("requests.post", post)
    controller = blooms.LOController("https://example.invalid")
    assert controller.generate_lo(stage, "Biology", "Cells", 2) == [{"lo": "First"}, {"lo": "Second"}]
    first, second = [json.loads(c.kwargs["data"]["custom_data"]) for c in post.call_args_list]
    assert first["stage"] == stage and first["topic"] == "Biology"
    assert second["additional_context"] == "Cells"
    assert first["action_verb"] and not first["deliverable"]
    assert second["deliverable"] and not second["action_verb"]


def test_unknown_stage_rejected_before_network(monkeypatch):
    post = Mock()
    monkeypatch.setattr("requests.post", post)
    with pytest.raises(ValueError, match="Invalid stage"):
        blooms.LOController("https://example.invalid").generate_lo("Unknown", "Topic")
    post.assert_not_called()


def test_objective_chat_preserves_prompt_and_topic(monkeypatch):
    provider = Mock()
    monkeypatch.setattr("lib.completions.main.OpenAI", provider)
    create = provider.return_value.chat.completions.create
    create.return_value.choices = [SimpleNamespace(message=SimpleNamespace(content="Compare two cells."))]
    assert blooms.lo_chat("analysis", "Cells") == "Compare two cells."
    system, user = create.call_args.kwargs["messages"]
    assert system == {"role": "system", "content": blooms.LO_PROMPT}
    assert user["role"] == "user" and "Cells" in user["content"] and "analysis" in user["content"]
