"""Exercise the authoring client without Flask, a database or network access."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from lib.edu.suggest import suggest_objectives
from lib.generation.client import MAX_PROMPT_CHARS, GenerationError, GenerationTask, generate_json
from lib.generation.context import MAX_AVOID_CHARS, MAX_LESSON_CHARS, avoid_section, lesson_text

TASK = GenerationTask(
    "example", "Draft the selected fields.",
    {"type": "object", "properties": {"title": {"type": "string"}, "hours": {"type": "integer"}},
     "required": ["title", "hours"], "additionalProperties": False},
    max_output_tokens=512,
)
VALID = '{"title":"Logic","hours":3}'


def fake(text=VALID, *, status="completed", output=()):
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(status=status, output=output, output_text=text)
    return client


def run(client, **options):
    return generate_json(TASK, "Draft", api_key="user-key", model="model", client=client, **options)


def test_structured_generation(monkeypatch):
    client = fake()
    factory = Mock(return_value=client)
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    assert run(None) == {"title": "Logic", "hours": 3}
    factory.assert_called_once_with(api_key="user-key", timeout=90.0, max_retries=0)
    client.responses.create.assert_called_once_with(
        model="model", instructions=TASK.instructions, input="Draft", store=False,
        max_output_tokens=512,
        text={"format": {"name": "example", "schema": TASK.schema, "strict": True, "type": "json_schema"}},
    )


@pytest.mark.parametrize("key,prompt", [(" ", "Draft"), (None, "Draft"), ("key", " "),
                                         ("key", "x" * (MAX_PROMPT_CHARS + 1))])
def test_reject_before_calling_provider(key, prompt, monkeypatch):
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    with pytest.raises(GenerationError):
        generate_json(TASK, prompt, api_key=key, model="model")
    factory.assert_not_called()


@pytest.mark.parametrize("text", [
    None, "not json", "null", "[]", "{}", '{"title":"L","hours":true}',
    '{"title":5,"hours":1}', '{"title":"L","hours":1,"published":true}',
])
def test_bad_envelope(text):
    with pytest.raises(GenerationError, match="wasn't valid"):
        run(fake(text))


@pytest.mark.parametrize("status,message", [(401, "rejected"), (429, "quota"), (500, "failed")])
def test_error_messages_are_safe(status, message, caplog):
    exc = Exception("private lesson and user-key")
    exc.status_code = status
    client = fake()
    client.responses.create.side_effect = exc
    with pytest.raises(GenerationError, match=message) as caught:
        run(client)
    client.responses.create.assert_called_once()
    assert "private lesson" not in str(caught.value) + caplog.text
    assert "user-key" not in str(caught.value) + caplog.text


def test_timeout():
    client = fake()
    client.responses.create.side_effect = TimeoutError()
    with pytest.raises(GenerationError, match="too long"):
        run(client)


def test_refusal_and_incomplete_override_valid_text():
    refusal = SimpleNamespace(content=[SimpleNamespace(type="refusal")])
    with pytest.raises(GenerationError, match="declined"):
        run(fake(output=[SimpleNamespace(), refusal]))
    with pytest.raises(GenerationError, match="stopped early"):
        run(fake(status="incomplete"))


def test_context_bounds_and_objective_cleaning():
    lesson = SimpleNamespace(title="Logic", overview="", content="x" * 50000,
                             examples="", exercises="", objectives=[])
    assert len(lesson_text(lesson)) == MAX_LESSON_CHARS
    avoid = ["Old", "x" * (MAX_AVOID_CHARS + 1), "Last"]
    assert avoid_section("Avoid:", avoid) == "\n\nAvoid:\n- Old\n- Last"
    data = {"objectives": [None, 2, {}, "  OLD ", "Explain a proof", "Explain  a proof"]}
    client = fake(json.dumps(data))
    assert suggest_objectives(lesson, "apply", api_key="k", model="m", client=client,
                              avoid=avoid) == ["Explain a proof"]
    assert len(client.responses.create.call_args.kwargs["input"]) <= MAX_PROMPT_CHARS
    with pytest.raises(GenerationError, match="wasn't valid"):
        suggest_objectives(lesson, "apply", api_key="k", model="m", client=fake('{"objectives":"string"}'))


def test_field_selection_limits_both_request_and_reply():
    subset = TASK.for_fields(["title"])
    client = fake('{"title":"Logic"}')
    assert generate_json(subset, "Draft", api_key="k", model="m", client=client) == {"title": "Logic"}
    schema = client.responses.create.call_args.kwargs["text"]["format"]["schema"]
    assert schema["required"] == ["title"] and schema["properties"] == {"title": {"type": "string"}}
    assert TASK.schema["required"] == ["title", "hours"]
    with pytest.raises(GenerationError, match="wasn't valid"):
        generate_json(subset, "Draft", api_key="k", model="m", client=fake())


@pytest.mark.parametrize("fields", [[], "title", ["title", "published"], [{}]])
def test_empty_or_unknown_field_selections(fields):
    with pytest.raises(GenerationError, match="supported fields"):
        TASK.for_fields(fields)
