"""Suggest learning objectives for a lesson at a Bloom's level, with the teacher's own OpenAI key."""
from __future__ import annotations

from openai import OpenAI

from lib.edu.taxonomy import ACTION_VERBS, BLOOMS_LEVELS
from lib.generation.client import GenerationError, GenerationTask, generate_json
from lib.generation.context import avoid_section, lesson_text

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


TASK = GenerationTask("objectives", INSTRUCTIONS, SCHEMA, max_output_tokens=2048)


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
    prompt += avoid_section("The lesson already has these objectives (don't repeat them):", avoid)
    raw = generate_json(TASK, prompt, api_key=api_key, model=model,
                        reasoning_effort=reasoning_effort, client=client)["objectives"]
    seen = {" ".join(a.lower().split()) for a in avoid}
    out = []
    for s in raw:
        if not isinstance(s, str):
            continue
        s = " ".join(s.split())
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    if not out:
        raise GenerationError("No new objectives this time. Try again or another level.")
    return out[:count]
