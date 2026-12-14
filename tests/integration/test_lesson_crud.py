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
