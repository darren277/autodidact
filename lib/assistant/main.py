"""The learning assistant, on OpenAI's Responses API.

Replaces the Assistants API version (threads/runs, retired by OpenAI on 2026-08-26).

Requests are stateless (``store=False``): the app keeps the conversation in its own
database and sends the recent history with each request, so nothing about a chat is
kept on OpenAI's side beyond the request itself. Within a single answer, tool calls are
resolved in a loop: the model's output items (including encrypted reasoning, which
reasoning models need to continue) are sent back together with the tool results.

`stream_answer` yields text deltas as they arrive; the route turns them into
server-sent events.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from openai import OpenAI

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 5


class AssistantError(Exception):
    """The model call failed or stopped early; the message is safe to show the user."""


# --- tools ------------------------------------------------------------------------

@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable[..., object]

    def definition(self) -> dict:
        # Responses API function tools are flat (not nested under "function").
        return {"type": "function", "name": self.name, "description": self.description,
                "parameters": self.parameters, "strict": True}


def _number_pair() -> dict:
    return {
        "type": "object",
        "properties": {"a": {"type": "number", "description": "First number"},
                       "b": {"type": "number", "description": "Second number"}},
        "required": ["a", "b"],
        "additionalProperties": False,
    }


# The tools the old assistant actually implemented. The learning tools defined in
# lib/tools/ (fetch_learning_material, generate_practice_problem, record_student_progress)
# are still placeholders returning canned text, so they are not offered to the model.
DEFAULT_TOOLS = [
    Tool("add_numbers", "Add two numbers exactly.", _number_pair(), lambda a, b: a + b),
    Tool("multiply_numbers", "Multiply two numbers exactly.", _number_pair(), lambda a, b: a * b),
]


def _run_tool(tools: dict[str, Tool], name: str, arguments: str) -> str:
    tool = tools.get(name)
    if tool is None:
        return json.dumps({"error": f"Unknown tool: {name}"})
    try:
        result = tool.fn(**json.loads(arguments or "{}"))
        return json.dumps({"result": result})
    except Exception as e:  # report to the model instead of failing the answer
        logger.warning("Tool %s failed: %s", name, e)
        return json.dumps({"error": f"{type(e).__name__}: {e}"})


# --- conversation -----------------------------------------------------------------

@dataclass
class Conversation:
    instructions: str
    history: list[dict] = field(default_factory=list)  # [{"role": "user"|"assistant", "content": str}]
    question: str = ""

    def input_items(self) -> list[dict]:
        items = [{"role": m["role"], "content": m["content"]} for m in self.history if m.get("content")]
        items.append({"role": "user", "content": self.question})
        return items


def stream_answer(conversation: Conversation, *, api_key: str, model: str,
                  reasoning_effort: str | None = None, tools: list[Tool] | None = None,
                  client: OpenAI | None = None) -> Iterator[str]:
    """Yield the answer's text as it streams in, running any tool calls in between."""
    client = client or OpenAI(api_key=api_key)
    tools = DEFAULT_TOOLS if tools is None else tools
    by_name = {t.name: t for t in tools}
    input_items = conversation.input_items()

    for _ in range(MAX_TOOL_ROUNDS + 1):
        kwargs = dict(
            model=model,
            instructions=conversation.instructions,
            input=input_items,
            store=False,
            stream=True,
        )
        if tools:
            kwargs["tools"] = [t.definition() for t in tools]
        if reasoning_effort:
            # Reasoning models only. Without stored state, the encrypted reasoning has to
            # come back to us so it can be replayed after tool calls.
            kwargs["reasoning"] = {"effort": reasoning_effort}
            kwargs["include"] = ["reasoning.encrypted_content"]

        response = None
        for event in client.responses.create(**kwargs):
            etype = getattr(event, "type", "")
            if etype == "response.output_text.delta":
                yield event.delta
            elif etype == "response.completed":
                response = event.response
            elif etype == "response.incomplete":
                reason = getattr(getattr(event.response, "incomplete_details", None), "reason", None)
                raise AssistantError(f"The answer was cut short ({reason or 'incomplete'}).")
            elif etype in ("response.failed", "error"):
                err = getattr(getattr(event, "response", None), "error", None) or event
                logger.error("Responses API error: %s", err)
                raise AssistantError(getattr(err, "message", None) or "The model request failed.")

        if response is None:
            raise AssistantError("The response stream ended unexpectedly.")

        calls = [item for item in response.output if item.type == "function_call"]
        if not calls:
            return

        # Replay everything the model produced (reasoning, messages, calls), then the results.
        input_items = input_items + [item.model_dump(by_alias=True, exclude_none=True)
                                     for item in response.output]
        for call in calls:
            logger.debug("Tool call %s(%s)", call.name, call.arguments)
            input_items.append({"type": "function_call_output", "call_id": call.call_id,
                                "output": _run_tool(by_name, call.name, call.arguments)})

    raise AssistantError("Stopped after too many tool calls.")
