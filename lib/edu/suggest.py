"""Suggest learning objectives for a lesson at a Bloom's level, with the teacher's own OpenAI key.

Uses the Responses API with a JSON schema, like quiz generation (lib/quiz/generate.py), and
the same short, safe-to-show errors (GenerationError).
"""
from __future__ import annotations

import json
import logging

from openai import OpenAI

from lib.edu.taxonomy import ACTION_VERBS, BLOOMS_LEVELS
from lib.quiz.generate import GenerationError, lesson_text

logger = logging.getLogger(__name__)

MAX_COUNT = 6
SCHEMA = {
    "type": "object",
    "properties": {"objectives": {"type": "array", "items": {"type": "string"}}},
    "required": ["objectives"],
    "additionalProperties": False,
}
INSTRUCTIONS = """You write learning objectives for a lesson, for a self-directed learner.

Each objective is one sentence that names a single observable outcome, starting with an action
verb that fits the requested Bloom's level (revised taxonomy). No "students will be able to",
no "understand"/"know"/"learn" as the verb, and nothing the lesson doesn't support. Be specific
to the lesson's content."""


def suggest_objectives(lesson, level: str, count: int = 3, *, api_key: str, model: str,
                       reasoning_effort: str | None = None, avoid=(), client: OpenAI | None = None) -> list[str]:
    if level not in BLOOMS_LEVELS:
        raise GenerationError("Pick a Bloom's level first.")
    count = max(1, min(int(count), MAX_COUNT))
    text = lesson_text(lesson)
    if len(text) < 80:
        raise GenerationError("This lesson doesn't have enough content to suggest objectives from yet.")
    prompt = (f"Write {count} learning objectives at the Bloom's level \"{level}\" "
              f"(typical verbs: {', '.join(ACTION_VERBS[level])}).\n\n<lesson>\n{text}\n</lesson>")
    if avoid:
        prompt += "\n\nThe lesson already has these objectives (don't repeat them):\n" + "\n".join(f"- {a}" for a in avoid)
    kwargs = dict(model=model, instructions=INSTRUCTIONS, input=prompt, store=False,
                  text={"format": {"type": "json_schema", "name": "objectives", "schema": SCHEMA, "strict": True}})
    if reasoning_effort:
        kwargs["reasoning"] = {"effort": reasoning_effort}
    client = client or OpenAI(api_key=api_key)
    try:
        response = client.responses.create(**kwargs)
        raw = json.loads(response.output_text)["objectives"]
    except (ValueError, KeyError, TypeError) as e:
        raise GenerationError("The model's reply wasn't valid. Try again.") from e
    except Exception as e:
        logger.warning("Objective suggestion failed: %s", e)
        status = getattr(e, "status_code", None)
        if status == 401:
            raise GenerationError("OpenAI rejected the API key. Check it in Settings.") from e
        if status == 429:
            raise GenerationError("OpenAI rate limit or quota reached. Try again shortly.") from e
        raise GenerationError("The request to OpenAI failed. Try again.") from e
    seen = {" ".join(a.lower().split()) for a in avoid}
    out = []
    for s in raw:
        s = " ".join(str(s).split())
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    if not out:
        raise GenerationError("No new objectives this time. Try again or another level.")
    return out[:count]
