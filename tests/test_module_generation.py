import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from database import db
from lib.generation.client import GenerationError
from lib.generation.module import draft_module
from models.lessons import Course, Module

URL = "/api/generation/module"
VALUES = {"title": "Logic", "difficulty": "intermediate", "module_order": "2"}


@pytest.mark.parametrize("fields,values", [
    (["published"], VALUES), (["course_id"], VALUES), ([], VALUES),
    (["assessment"], {**VALUES, "module_order": "-1"}),
    (["resources"], {**VALUES, "title": " "}),
    (["overview"], {**VALUES, "difficulty": "invalid"}),
    (["description"], {**VALUES, "prerequisites": "bad"}),
    (["learning_outcomes"], {**VALUES, "learning_outcomes": [None]}),
])
def test_invalid_module_request_skips_generation(fields, values):
    fake = Mock()
    with pytest.raises(GenerationError):
        draft_module(fields, values, course=None, api_key="key", model="m", client=fake)
    fake.responses.create.assert_not_called()


def test_module_suggestions_use_selected_context_and_never_save(app, client, clean_db, monkeypatch):
    client.get("/login/dev")
    with app.app_context():
        course = Course(title="Reasoning", objectives='["Evaluate proofs"]',
                        requirements='["Algebra"]', rationale="For beginners")
        current = Module(title="Original", course=course, order=2)
        db.session.add_all([Module(title="Later", order=3, course=course), current,
                            Module(title="First", order=1, course=course)])
        db.session.commit()
        body = {"course_id": course.id, "module_id": current.id,
                "values": {**VALUES, "learning_outcomes": ["Read proofs"], "lessons": ["Induction"],
                           "prerequisites": ["Sets"], "description": "New text", "csrf_token": "private"},
                "fields": ["learning_outcomes"], "api_key": "ignore"}
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    assert client.post(URL, json=body).status_code == 403
    client.post("/toggle_mode", json={"mode": "teacher"})
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: None)
    assert "Settings" in client.post(URL, json=body).json["error"]
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "teacher-key")
    for data, status in [([], 400), ({"course_id": True}, 400), ({"course_id": 999}, 404),
                         ({**body, "module_id": 999}, 404), ({**body, "fields": ["order"]}, 400)]:
        assert client.post(URL, json=data).status_code == status
    factory.assert_not_called()
    create = factory.return_value.responses.create
    create.return_value = SimpleNamespace(status="completed", output=[],
        output_text='{"learning_outcomes":["read PROOFS","Check  validity","Check validity"]}')
    response = client.post(URL, json=body)
    assert response.json == {"suggestions": {"learning_outcomes": ["Check validity"]}}
    assert factory.call_args.kwargs["api_key"] == "teacher-key"
    call = create.call_args.kwargs
    assert call["text"]["format"]["schema"]["required"] == ["learning_outcomes"]
    assert "private" not in call["input"]
    prompt = json.loads(call["input"])
    assert prompt["module"]["lessons"] == ["Induction"]
    assert prompt["module"]["prerequisites"] == ["Sets"]
    assert prompt["module"]["description"] == "New text"
    assert prompt["course"]["entry_requirements"] == ["Algebra"]
    assert [row["title"] for row in prompt["course"]["other_modules"]] == ["First", "Later"]
    for invalid in ('{"learning_outcomes":[null]}', '{"learning_outcomes":["Read proofs"]}',
                    '{"learning_outcomes":["Something"],"published":true}'):
        create.return_value.output_text = invalid
        assert client.post(URL, json=body).status_code == 400
    with app.app_context():
        original = db.session.get(Module, body["module_id"])
        assert original.title == "Original" and not original.get_learning_outcomes()
