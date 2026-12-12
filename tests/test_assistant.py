"""The Responses API assistant: streaming, tool calls, and the submit -> /stream flow.

OpenAI is replaced by a fake client that replays scripted streams built from the SDK's
own item types, and records every request it receives.
"""
import json
from types import SimpleNamespace

import pytest
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
from openai.types.responses import ResponseReasoningItem

import lib.assistant.main as assistant
from lib.assistant.main import AssistantError, Conversation, stream_answer


# --- fake OpenAI --------------------------------------------------------------------

def _text_item(text):
    return ResponseOutputMessage(id="msg_1", type="message", role="assistant", status="completed",
                                 content=[ResponseOutputText(type="output_text", text=text, annotations=[])])


def text_turn(*chunks):
    """A streamed response that just answers with text."""
    events = [SimpleNamespace(type="response.output_text.delta", delta=c) for c in chunks]
    events.append(SimpleNamespace(type="response.completed",
                                  response=SimpleNamespace(output=[_text_item("".join(chunks))])))
    return events


def tool_turn(name, arguments, call_id="call_1"):
    """A streamed response that reasons, then calls a tool."""
    output = [
        ResponseReasoningItem(id="rs_1", type="reasoning", summary=[], encrypted_content="opaque=="),
        ResponseFunctionToolCall(id="fc_1", type="function_call", call_id=call_id, name=name,
                                 arguments=json.dumps(arguments), status="completed"),
    ]
    return [SimpleNamespace(type="response.completed", response=SimpleNamespace(output=output))]


class FakeOpenAI:
    """Stands in for openai.OpenAI; each responses.create() call pops the next script."""
    scripts: list = []
    requests: list = []

    def __init__(self, api_key=None):
        self.api_key = api_key
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        FakeOpenAI.requests.append(kwargs)
        return iter(FakeOpenAI.scripts.pop(0))


@pytest.fixture
def fake_openai(monkeypatch):
    FakeOpenAI.scripts, FakeOpenAI.requests = [], []
    monkeypatch.setattr(assistant, "OpenAI", FakeOpenAI)
    return FakeOpenAI


# --- stream_answer ------------------------------------------------------------------

def test_streams_text_and_sends_stateless_request(fake_openai):
    fake_openai.scripts = [text_turn("Hello", " there")]
    conv = Conversation("Be helpful.", [{"role": "user", "content": "hi"},
                                        {"role": "assistant", "content": "hey"}], "And now?")
    out = list(stream_answer(conv, api_key="sk", model="gpt-6-luna", reasoning_effort="low"))

    assert out == ["Hello", " there"]
    req = fake_openai.requests[0]
    assert req["model"] == "gpt-6-luna" and req["instructions"] == "Be helpful."
    assert req["store"] is False and req["stream"] is True
    assert req["reasoning"] == {"effort": "low"} and req["include"] == ["reasoning.encrypted_content"]
    assert req["input"] == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hey"},
                            {"role": "user", "content": "And now?"}]
    assert {t["name"] for t in req["tools"]} == {"add_numbers", "multiply_numbers"}
    assert all(t["type"] == "function" and "function" not in t for t in req["tools"])  # flat format


def test_no_reasoning_params_for_non_reasoning_models(fake_openai):
    fake_openai.scripts = [text_turn("ok")]
    list(stream_answer(Conversation("x", question="q"), api_key="sk", model="gpt-4o", reasoning_effort=None))
    assert "reasoning" not in fake_openai.requests[0] and "include" not in fake_openai.requests[0]


def test_tool_call_round_trip(fake_openai):
    fake_openai.scripts = [tool_turn("add_numbers", {"a": 1234, "b": 5678}), text_turn("The sum is 6912.")]
    out = "".join(stream_answer(Conversation("x", question="Add 1234 and 5678"), api_key="sk", model="m"))

    assert out == "The sum is 6912."
    second = fake_openai.requests[1]["input"]
    # The reasoning item (with its encrypted content) and the call are replayed, then the result.
    assert second[-3]["type"] == "reasoning" and second[-3]["encrypted_content"] == "opaque=="
    assert second[-2]["type"] == "function_call" and second[-2]["call_id"] == "call_1"
    assert second[-1] == {"type": "function_call_output", "call_id": "call_1",
                          "output": json.dumps({"result": 6912})}


def test_tool_errors_go_back_to_the_model(fake_openai):
    fake_openai.scripts = [tool_turn("no_such_tool", {}), text_turn("Sorry.")]
    "".join(stream_answer(Conversation("x", question="q"), api_key="sk", model="m"))
    assert "Unknown tool" in fake_openai.requests[1]["input"][-1]["output"]


def test_failed_response_raises(fake_openai):
    fake_openai.scripts = [[SimpleNamespace(type="response.failed",
                                            response=SimpleNamespace(error=SimpleNamespace(message="boom")))]]
    with pytest.raises(AssistantError, match="boom"):
        list(stream_answer(Conversation("x", question="q"), api_key="sk", model="m"))


def test_runaway_tool_loop_is_stopped(fake_openai):
    fake_openai.scripts = [tool_turn("add_numbers", {"a": 1, "b": 1}) for _ in range(10)]
    with pytest.raises(AssistantError, match="too many tool calls"):
        list(stream_answer(Conversation("x", question="q"), api_key="sk", model="m"))


# --- routes -------------------------------------------------------------------------

@pytest.fixture
def signed_in(app, client):
    """Dev-login user with an OpenAI key, and a lesson to ask about."""
    from database import db
    from models.lessons import Chat, Course, Lesson, Message, Module
    from models.user import User, UserIdentity
    from settings import MASTER_ENCRYPTION_KEY
    with app.app_context():
        Message.query.delete(); Chat.query.delete()
        UserIdentity.query.delete(); User.query.delete()
        db.session.commit()
    client.get("/login/dev")
    with app.app_context():
        user = User.query.one()
        user.set_api_key("sk-test", MASTER_ENCRYPTION_KEY)
        course = Course(title="C"); db.session.add(course); db.session.flush()
        module = Module(title="Algebra", course_id=course.id); db.session.add(module); db.session.flush()
        lesson = Lesson(title="Quadratics", content="ax^2+bx+c=0", module_id=module.id)
        db.session.add(lesson); db.session.commit()
        return SimpleNamespace(user_id=user.id, lesson_id=lesson.id)


def _sse_events(body: str):
    events = []
    for block in body.strip().split("\n\n"):
        name, data = "message", None
        for line in block.split("\n"):
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        events.append((name, data))
    return events


def _ask(client, lesson_id, question):
    r = client.post("/api/submit_question", json={"lesson_id": lesson_id, "question": question})
    assert r.status_code == 200, r.get_json()
    return client.get(f"/stream?channel={r.get_json()['thread_id']}").get_data(as_text=True)


def test_lesson_question_streams_and_saves_history(app, client, signed_in, fake_openai):
    fake_openai.scripts = [text_turn("Line one\n", "line two"), text_turn("Yes.")]
    events = _sse_events(_ask(client, signed_in.lesson_id, "What is a quadratic?"))

    assert events[:2] == [("message", {"delta": "Line one\n"}), ("message", {"delta": "line two"})]
    assert events[-1] == ("complete", {"complete": True, "full_message": "Line one\nline two"})
    req = fake_openai.requests[0]
    assert "Quadratics" in req["instructions"] and "ax^2+bx+c=0" in req["instructions"]
    assert len(fake_openai.requests) == 1

    # Second question: the first exchange is sent as history, and both are saved once each.
    _ask(client, signed_in.lesson_id, "Can it have two roots?")
    assert fake_openai.requests[1]["input"] == [
        {"role": "user", "content": "What is a quadratic?"},
        {"role": "assistant", "content": "Line one\nline two"},
        {"role": "user", "content": "Can it have two roots?"},
    ]
    history = client.get(f"/api/chat_history/{signed_in.lesson_id}").get_json()["messages"]
    assert [(m["type"], m["content"]) for m in history] == [
        ("user", "What is a quadratic?"), ("assistant", "Line one\nline two"),
        ("user", "Can it have two roots?"), ("assistant", "Yes."),
    ]


def test_stream_token_is_single_use(client, signed_in, fake_openai):
    fake_openai.scripts = [text_turn("ok")]
    token = client.post("/api/submit_question", json={"lesson_id": signed_in.lesson_id,
                                                      "question": "q"}).get_json()["thread_id"]
    client.get(f"/stream?channel={token}").get_data()
    events = _sse_events(client.get(f"/stream?channel={token}").get_data(as_text=True))
    assert events == [("failure", {"error": "This request has expired. Please ask again."})]


def test_model_failure_reaches_the_browser(client, signed_in, fake_openai):
    fake_openai.scripts = [[SimpleNamespace(type="response.failed",
                                            response=SimpleNamespace(error=SimpleNamespace(message="Model overloaded")))]]
    events = _sse_events(_ask(client, signed_in.lesson_id, "q"))
    assert events == [("failure", {"error": "Model overloaded"})]


def test_general_chat_ask(client, signed_in, fake_openai):
    fake_openai.scripts = [text_turn("Hi!")]
    token = client.post("/ask", json={"question": "hello"}).get_json()["thread_id"]
    events = _sse_events(client.get(f"/stream?channel={token}").get_data(as_text=True))
    assert events[-1] == ("complete", {"complete": True, "full_message": "Hi!"})
    assert fake_openai.requests[0]["input"] == [{"role": "user", "content": "hello"}]


def test_requires_api_key(app, client, signed_in):
    from database import db
    from models.user import User
    with app.app_context():
        u = db.session.get(User, signed_in.user_id)
        u.set_api_key(None, "")
        db.session.commit()
    r = client.post("/api/submit_question", json={"lesson_id": signed_in.lesson_id, "question": "q"})
    assert r.status_code == 400 and "API key" in r.get_json()["error"]
