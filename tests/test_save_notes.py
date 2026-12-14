import pytest

from database import db
from models.lessons import Lesson, Notes


@pytest.fixture
def lesson(app, client, clean_db):
    client.get("/login/dev")
    with app.app_context():
        item = Lesson(title="Testing")
        db.session.add(item)
        db.session.commit()
        return item.id


def test_save_notes(app, client, lesson):
    for content in ("first", "revised"):
        response = client.post("/api/save_notes", json={"lesson_id": lesson, "content": content})
        assert response.status_code == 200 and response.json["success"]
        assert client.get(f"/api/get_notes/{lesson}").json["content"] == content
    with app.app_context():
        assert Notes.query.count() == 1


def test_get_notes(client, lesson):
    assert client.get(f"/api/get_notes/{lesson}").json == {"success": True, "content": ""}


def test_mark_lesson_complete(client, lesson):
    result = client.post("/api/mark_lesson_complete", json={"lesson_id": lesson})
    assert result.status_code == 200 and result.json["is_completed"]
    assert result.json["new_percentage"] == 100


def test_submit_question(client, lesson):
    result = client.post("/api/submit_question", json={"lesson_id": lesson, "question": "Why?"})
    assert result.status_code == 400 and "API key" in result.json["error"]
