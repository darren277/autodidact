"""Stateless structured generation. No Flask, database, or implicit server key."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from math import isfinite

from openai import APITimeoutError, OpenAI

logger = logging.getLogger(__name__)
MAX_PROMPT_CHARS = 32_000


class GenerationError(Exception):
    """A short message suitable for displaying in the editor."""


@dataclass(frozen=True)
class GenerationTask:
    """Server-defined output contract and budget for one authoring operation."""

    name: str
    instructions: str
    schema: dict
    max_output_tokens: int

    def for_fields(self, fields: list[str]) -> GenerationTask:
        """Restrict a form task to an explicit subset of its server-defined fields."""
        properties = self.schema["properties"]
        if not isinstance(fields, list) or not fields or any(
            not isinstance(key, str) or key not in properties for key in fields
        ):
            raise GenerationError("Select one or more supported fields to generate.")
        selected = {key: properties[key] for key in fields}
        return replace(self, schema={**self.schema, "properties": selected, "required": list(selected)})


def _read_response(response, task: GenerationTask) -> dict:
    if getattr(response, "status", "completed") != "completed":
        raise GenerationError("The model stopped early. Try a smaller request.")
    for item in getattr(response, "output", None) or ():
        for part in getattr(item, "content", None) or ():
            if getattr(part, "type", None) == "refusal":
                raise GenerationError("The model declined this request. Try revising the material.")

    invalid = "The model's reply wasn't valid. Try again."
    try:
        data = json.loads(getattr(response, "output_text", None))
    except (ValueError, TypeError, RecursionError) as exc:
        raise GenerationError(invalid) from exc
    # Strict schemas require every top-level field. Nested values are checked by
    # each authoring workflow so one unusable item needn't discard a whole batch.
    properties = task.schema["properties"]
    if not isinstance(data, dict) or data.keys() != properties.keys():
        raise GenerationError(invalid)
    types = {"array": list, "object": dict, "string": str, "integer": int,
             "number": (int, float), "boolean": bool}
    for key, spec in properties.items():
        value = data[key]
        expected = spec["type"]
        if isinstance(value, float) and not isfinite(value):
            raise GenerationError(invalid)
        if not isinstance(value, types[expected]) or (isinstance(value, bool) and expected != "boolean"):
            raise GenerationError(invalid)
    return data


def generate_json(task: GenerationTask, prompt: str, *, api_key: str, model: str,
                  reasoning_effort: str | None = None, client: OpenAI | None = None) -> dict:
    """Make one bounded request. The caller owns the prompt and domain validation."""
    if not api_key or not api_key.strip():
        raise GenerationError("Add your OpenAI API key in Settings to generate content.")
    if not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
        raise GenerationError(f"Enter some material and use at most {MAX_PROMPT_CHARS:,} characters.")
    kwargs = dict(
        model=model, instructions=task.instructions, input=prompt, store=False,
        max_output_tokens=task.max_output_tokens,
        text={"format": {"type": "json_schema", "name": task.name,
                         "schema": task.schema, "strict": True}},
    )
    if reasoning_effort:
        kwargs["reasoning"] = {"effort": reasoning_effort}
    try:
        if client is None:
            # Keep one click to one attempt, within the web worker's timeout.
            client = OpenAI(api_key=api_key, timeout=90.0, max_retries=0)
        response = client.responses.create(**kwargs)
    except Exception as exc:
        # SDK exception text may include the user's input or part of their key.
        status = getattr(exc, "status_code", None)
        logger.warning("Generation failed for %s (%s)", task.name, type(exc).__name__)
        if status == 401:
            message = "OpenAI rejected the API key. Check it in Settings."
        elif status == 429:
            message = "OpenAI rate limit or quota reached. Try again shortly."
        elif isinstance(exc, (APITimeoutError, TimeoutError)):
            message = "OpenAI took too long to respond. Try a smaller request."
        else:
            message = "The request to OpenAI failed. Try again."
        raise GenerationError(message) from exc
    return _read_response(response, task)
