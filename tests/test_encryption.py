from models.user import User


def test_encryption():
    user = User()
    user.set_api_key("example", "master")
    assert user.encrypted_api_key and user.encrypted_api_key != "example"
    assert user.get_api_key("master") == "example"
    assert user.get_api_key("wrong") is None


def test_user_model():
    user = User()
    assert user.get_api_key("master") is None
    user.set_api_key("example", "master")
    first = user.encrypted_api_key
    user.set_api_key("example", "master")
    assert first != user.encrypted_api_key
    assert user.get_api_key("master") == "example"
