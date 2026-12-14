"""Exercise the hierarchy from tests/integration/lessons_crud.py without a separate server."""


def test_course_module_lesson_lifecycle(client, clean_db):
    client.get("/login/dev")
    paths = []

    def exercise(resource, **fields):
        url = f"/api/{resource}s"
        assert client.post(url, json={}).status_code == 400
        assert client.post(url, json={"title": "Initial", **fields}).status_code == 200
        item, = client.get(url).json
        path = f"{url}/{item['id']}"
        paths.append(path)
        assert client.get(path).json["title"] == "Initial"
        assert client.put(path, json={"title": "Updated", **fields}).status_code == 200
        assert client.get(path).json["title"] == "Updated"
        return item["id"]

    course = exercise("course")
    module = exercise("module", course_id=course)
    exercise("lesson", module_id=module, content="Example")
    for path in reversed(paths):
        assert client.delete(path).status_code == 200
        assert client.get(path).status_code == 404


def test_invalid_lesson_edits_and_progress_do_not_change_saved_data(app, client, clean_db):
    from database import db
    from models.lessons import Lesson, UserProgress

    client.get("/login/dev")
    with app.app_context():
        lesson = Lesson(title="Original", content="Keep this")
        db.session.add(lesson)
        db.session.commit()
        key = lesson.id

    url = f"/api/lessons/{key}"
    result = client.put(url, json={"title": "Overwrite", "content": "Changed", "module_id": 999})
    assert result.status_code == 400
    assert client.get(url).json["title"] == "Original"

    payload = {"lesson_id": str(key), "percentage": 35, "time_spent_minutes": 12}
    assert client.post("/api/update_lesson_progress", json=payload).status_code == 200
    assert client.post("/api/update_lesson_progress", json=payload | {"time_spent_minutes": -1}).status_code == 400
    assert client.post("/api/mark_lesson_complete", json=payload | {"percentage": 101}).status_code == 400
    with app.app_context():
        saved = UserProgress.query.one()
        assert (saved.percentage_completed, saved.time_spent_minutes, saved.is_completed) == (35, 12, False)
