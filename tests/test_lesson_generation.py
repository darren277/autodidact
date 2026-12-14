import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from database import db
from lib.generation.client import GenerationError
from lib.generation.lesson import draft_lesson
from models.curriculum import LearningObjective
from models.lessons import Course, Lesson, Module

URL = "/api/generation/lesson"
VALUES = {"title": "Clouds", "difficulty": "beginner", "lesson_order": "2",
          "estimated_hours": "1", "estimated_minutes": "15"}


@pytest.mark.parametrize("fields,changes", [
    (["objectives"], {}), (["published"], {}), (["lesson_id"], {}), ([], {}),
    (["content"], {"title": " "}), (["exercises"], {"difficulty": "invalid"}),
    (["examples"], {"lesson_order": "0"}), (["overview"], {"tags": [False]}),
    (["content"], {"estimated_minutes": "60"}), (["content"], {"estimated_hours": "-2"}),
    (["content"], {"content": "x" * 16001}),
])
def test_invalid_lesson_input_skips_generation(fields, changes):
    fake = Mock()
    with pytest.raises(GenerationError):
        draft_lesson(fields, {**VALUES, **changes}, module=None, api_key="key", model="m", client=fake)
    fake.responses.create.assert_not_called()


@pytest.mark.parametrize("response", [
    {"duration_minutes": 0}, {"duration_minutes": -1}, {"duration_minutes": True},
    {"duration_minutes": 1.5}, {"duration_minutes": "35"}, {"duration_minutes": 2147483648},
    {"overview": " "}, {"content": "a\x00b"}, {"exercises": "x" * 8001},
])
def test_invalid_lesson_output(response):
    parent = SimpleNamespace(title="Weather", description="", overview="", assessment="",
                             course=None, lessons=[], get_learning_outcomes=lambda: [])
    fake = Mock()
    fake.responses.create.return_value = SimpleNamespace(status="completed", output=[],
                                                         output_text=json.dumps(response))
    with pytest.raises(GenerationError):
        draft_lesson(list(response), VALUES, module=parent, api_key="key", model="m", client=fake)


def test_lesson_generation_is_teacher_only_and_read_only(app, client, clean_db, monkeypatch):
    client.get("/login/dev")
    with app.app_context():
        course = Course(title="Meteorology", objectives='["Explain weather"]')
        module = Module(title="Weather", course=course, learning_outcomes='["Read forecasts"]')
        lesson = Lesson(title="Old title", module=module, content="Original", order=2)
        objective = LearningObjective(lesson=lesson, statement="Classify clouds", blooms_level="apply",
                                      acceptance_criteria="Identify two types")
        db.session.add_all([objective, Lesson(title="Storms", module=module, order=3),
                            Lesson(title="Humidity", module=module, order=1)])
        db.session.commit()
        body = {"module_id": module.id, "lesson_id": lesson.id, "fields": ["examples"],
                "values": {**VALUES, "content": "Current notes", "prerequisites": ["Humidity"],
                           "related_lessons": ["Storms"], "private_notes": "excluded"},
                "api_key": "ignore", "model": "ignore"}
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    assert client.post(URL, json=body).status_code == 403
    client.post("/toggle_mode", json={"mode": "teacher"})
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: None)
    assert "Settings" in client.post(URL, json=body).json["error"]
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "teacher-key")
    for data, status in [([], 400), ({"module_id": True}, 400), ({"module_id": 999}, 404),
                         ({**body, "lesson_id": False}, 400), ({**body, "lesson_id": 999}, 404),
                         ({**body, "fields": ["module_id"]}, 400)]:
        assert client.post(URL, json=data).status_code == status
    factory.assert_not_called()
    create = factory.return_value.responses.create
    create.return_value = SimpleNamespace(status="completed", output=[], output_text='{"examples":"**Cumulus**"}')
    assert client.post(URL, json=body).json == {"suggestions": {"examples": "**Cumulus**"}}
    assert factory.call_args.kwargs["api_key"] == "teacher-key"
    call = create.call_args.kwargs
    assert call["model"] != "ignore" and call["text"]["format"]["schema"]["required"] == ["examples"]
    assert "excluded" not in call["input"]
    prompt = json.loads(call["input"])
    assert prompt["module"]["course"]["objectives"] == ["Explain weather"]
    assert [other["title"] for other in prompt["module"]["other_lessons"]] == ["Humidity", "Storms"]
    assert prompt["lesson"]["content"] == "Current notes"
    assert prompt["lesson"]["prerequisites"] == ["Humidity"]
    assert prompt["lesson"]["related_lessons"] == ["Storms"]
    assert prompt["lesson"]["objectives"] == [{"statement": "Classify clouds", "blooms_level": "apply",
                                               "acceptance_criteria": "Identify two types"}]
    create.return_value.output_text = '{"examples":"New","content":"unrequested"}'
    assert client.post(URL, json=body).status_code == 400
    with app.app_context():
        saved = db.session.get(Lesson, body["lesson_id"])
        assert saved.content == "Original" and not saved.examples and not saved.published
        assert saved.objectives[0].statement == "Classify clouds"
