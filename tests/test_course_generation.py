import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from database import db
from lib.generation.client import GenerationError
from lib.generation.course import draft_course
from models.lessons import Course, Module

URL = "/api/generation/course"


def model(response):
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="completed", output=[], output_text=json.dumps(response))
    return client


def test_course_fields_and_context():
    fake = model({"objectives": [" Measure  pH ", "Map sites", "map SITES"],
                  "requirements": [], "overview": "  ## Plan\n\nObserve. "})
    values = {"title": "Water", "objectives": ["Measure pH"], "prerequisite_courses": ["Chemistry"],
              "published": True, "csrf_token": "never send"}
    result = draft_course(["objectives", "requirements", "overview"], values, "Use fieldwork",
                          api_key="key", model="m", client=fake)
    assert result == {"objectives": ["Map sites"], "overview": "## Plan\n\nObserve."}
    call = fake.responses.create.call_args.kwargs
    assert call["text"]["format"]["schema"]["required"] == ["objectives", "requirements", "overview"]
    assert "never send" not in call["input"]
    assert json.loads(call["input"])["course"]["prerequisite_courses"] == ["Chemistry"]


@pytest.mark.parametrize("fields,values", [
    (["published"], {"title": "T"}), (["title"], {"title": "T"}), ([], {"title": "T"}),
    (["overview"], {"title": " "}), (["overview"], {"title": "T", "objectives": "x"}),
    (["description"], {"title": "T", "overview": "x" * 16001}),
])
def test_invalid_input_never_calls_model(fields, values):
    fake = model({})
    with pytest.raises(GenerationError):
        draft_course(fields, values, api_key="key", model="m", client=fake)
    fake.responses.create.assert_not_called()


@pytest.mark.parametrize("response", [
    {"objectives": [None]}, {"objectives": ["Already there"]}, {"requirements": []},
    {"estimated_hours": 0}, {"estimated_hours": -2}, {"estimated_hours": True},
    {"rationale": " "}, {"overview": "x" * 12001}, {"requirements": ["x"] * 7},
])
def test_invalid_or_duplicate_suggestions(response):
    with pytest.raises(GenerationError):
        draft_course(list(response), {"title": "Topic", "objectives": ["already there"]},
                     api_key="key", model="m", client=model(response))


def test_teacher_course_endpoint_is_read_only(app, client, clean_db, monkeypatch):
    client.get("/login/dev")
    fake = model({"description": "Try this"})
    factory = Mock(return_value=fake)
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    body = {"fields": ["description"], "values": {"title": "Edited title"}, "model": "ignore"}
    assert client.post(URL, json=body).status_code == 403
    client.post("/toggle_mode", json={"mode": "teacher"})
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: None)
    assert "Settings" in client.post(URL, json=body).json["error"]
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "my-key")
    assert client.post(URL, json=[]).status_code == 400
    assert client.post(URL, json={**body, "course_id": 999}).status_code == 404
    factory.assert_not_called()
    assert client.post(URL, json=body).json == {"suggestions": {"description": "Try this"}}
    with app.app_context():
        assert Course.query.count() == 0
        course = Course(title="Original", description="My text")
        db.session.add_all([Module(title="Two", course=course, order=2), Module(title="One", course=course, order=1)])
        db.session.commit()
        body["course_id"] = course.id
    assert client.post(URL, json=body).status_code == 200
    assert factory.call_args.kwargs["api_key"] == "my-key"
    call = fake.responses.create.call_args.kwargs
    assert call["model"] != "ignore"
    prompt = json.loads(call["input"])
    assert prompt["existing_modules"] == ["One", "Two"]
    assert prompt["course"]["title"] == "Edited title"
    with app.app_context():
        assert Course.query.one().description == "My text"
