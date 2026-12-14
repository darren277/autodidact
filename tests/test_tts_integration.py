from database import db
from models.user import User
from settings import MASTER_ENCRYPTION_KEY
from utils.api_key_manager import get_user_api_key, has_user_api_key


def test_tts_with_api_key(app, client, clean_db, monkeypatch):
    client.get("/login/dev")
    with app.app_context():
        user = User.query.one()
        user.set_api_key("test-value", MASTER_ENCRYPTION_KEY)
        db.session.commit()
        assert has_user_api_key(user.sub)
        assert get_user_api_key(user.sub) == "test-value"

    class FakeSpeech:
        def __init__(self, *args, api_key):
            assert api_key == "test-value"

        async def speak(self, message):
            assert message == "Welcome"
            return b"audio"

    monkeypatch.setattr("routes.tts.TTS", FakeSpeech)
    result = client.post("/tts", data={"message": "Welcome"})
    assert result.mimetype == "audio/wav" and result.data == b"audio"


def test_tts_route_integration(client, clean_db):
    client.get("/login/dev")
    result = client.post("/tts", data={"message": "Welcome"})
    assert result.status_code == 400 and "API key" in result.json["error"]
