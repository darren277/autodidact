def test_mode_toggle(client, clean_db):
    client.get("/login/dev")
    for mode in ("teacher", "student"):
        response = client.post("/toggle_mode", json={"mode": mode})
        assert response.status_code == 200 and response.json["mode"] == mode
        with client.session_transaction() as session:
            assert session["user"]["mode"] == mode


def test_mode_context_switching(client, clean_db):
    client.get("/login/dev")
    client.post("/toggle_mode", json={"mode": "student"})
    assert client.post("/toggle_mode", json={"mode": "invalid"}).status_code == 400
    assert client.post("/toggle_mode", json={}).json["mode"] == "teacher"
