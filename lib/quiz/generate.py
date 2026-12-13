"""Generate multiple-choice questions from a lesson with the OpenAI Responses API.

Used by teachers (routes/quiz_authoring.py): questions land in a draft deck for review
before anyone else sees them. The request is stateless (``store=False``) and uses the
teacher's own API key. Output is forced into a JSON schema (structured outputs), then
checked again here, because a draft full of broken cards is worse than a short one.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from openai import OpenAI

from database import db
from models.quiz import DeckCard, front_key

logger = logging.getLogger(__name__)

LETTERS = ("A", "B", "C", "D")
MIN_COUNT, MAX_COUNT, DEFAULT_COUNT = 3, 15, 8
MAX_LESSON_CHARS = 24_000  # plenty for a lesson; keeps one request small

INSTRUCTIONS = """\
You write multiple-choice quiz questions that check whether a student understood a lesson.

Rules:
- Base every question only on the lesson text provided. Do not test facts the lesson doesn't teach.
- Test understanding and application (what happens, which one fits, why), not trivia such as
  exact wording or headings.
- Each question has exactly four options, A to D. Wrong options must be plausible mistakes a
  student could make, about the same length and style as the right one.
- Usually exactly one option is correct. Only when a question begins with "Select all that
  apply:" may more than one be correct.
- Never use "All of the above", "None of the above", or options that refer to other options.
- Spread the correct letter across A-D instead of favouring one position.
- Each question must stand alone: no "in the example above" or "as mentioned earlier".
- The explanation is one or two sentences saying why the correct option is correct.
- Do not repeat or closely paraphrase any question listed under "Already in this quiz".
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "choices": {
                        "type": "object",
                        "properties": {k: {"type": "string"} for k in LETTERS},
                        "required": list(LETTERS),
                        "additionalProperties": False,
                    },
                    "correct": {"type": "array", "items": {"type": "string", "enum": list(LETTERS)}},
                    "explanation": {"type": "string"},
                },
                "required": ["question", "choices", "correct", "explanation"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["questions"],
    "additionalProperties": False,
}


class GenerationError(Exception):
    """Generation failed; the message is safe to show the teacher."""


@dataclass
class Question:
    question: str
    choices: dict[str, str]
    correct: list[str]
    explanation: str


def lesson_text(lesson) -> str:
    """The parts of a lesson worth writing questions about, as plain text."""
    parts = [f"Lesson: {lesson.title}"]
    module = getattr(lesson, "module", None)
    if module is not None and module.title:
        parts.append(f"Module: {module.title}")
    from lib.edu.taxonomy import objective_lines
    objectives = objective_lines(lesson)
    if objectives:
        parts.append("Learning objectives:\n" + "\n".join(f"- {o}" for o in objectives))
    for label, value in (("Overview", lesson.overview), ("Content", lesson.content),
                         ("Examples", lesson.examples), ("Exercises", lesson.exercises)):
        if value and value.strip():
            parts.append(f"{label}:\n{value.strip()}")
    text = "\n\n".join(parts)
    return text[:MAX_LESSON_CHARS]


def module_material(module, brief: str | None = None):
    """A whole module, shaped like a lesson for `generate_questions` (for module-level quizzes
    such as exams): every lesson's overview and content, and every lesson's objectives.
    `brief` (e.g. the exam's description) goes first, as the overview."""
    from types import SimpleNamespace
    lessons = sorted(module.lessons, key=lambda l: (l.order or 0, l.id))
    sections = []
    for lesson in lessons:
        body = "\n\n".join(v.strip() for v in (lesson.overview, lesson.content) if v and v.strip())
        sections.append(f"### {lesson.title}\n{body}" if body else f"### {lesson.title}")
    return SimpleNamespace(
        title=f"{module.title} (the whole module)", module=None, overview=brief or module.overview,
        content="\n\n".join(sections), examples=None, exercises=None,
        objectives=[o for lesson in lessons for o in lesson.objectives])


def clean(raw: list[dict], avoid: list[str] = ()) -> list[Question]:
    """Keep well-formed questions, dropping duplicates (of each other and of `avoid`)."""
    seen = {front_key(q) for q in avoid}
    out = []
    for item in raw:
        try:
            q = " ".join(str(item["question"]).split())
            choices = {k: " ".join(str(item["choices"][k]).split()) for k in LETTERS}
            correct = sorted({str(c).strip().upper() for c in item["correct"]})
            explanation = " ".join(str(item.get("explanation", "")).split())
        except (KeyError, TypeError, AttributeError):
            continue
        if not q or not all(choices.values()) or not correct:
            continue
        if not set(correct) <= set(LETTERS):
            continue
        if len({v.casefold() for v in choices.values()}) < len(LETTERS):  # duplicate options
            continue
        if len(correct) > 1 and not q.lower().startswith("select all that apply"):
            q = f"Select all that apply: {q}"
        key = front_key(q)
        if key in seen:
            continue
        seen.add(key)
        out.append(Question(q, choices, correct, explanation))
    return out


def _call_model(client: OpenAI, *, model: str, reasoning_effort: str | None, prompt: str) -> list[dict]:
    kwargs = dict(
        model=model,
        instructions=INSTRUCTIONS,
        input=prompt,
        store=False,
        text={"format": {"type": "json_schema", "name": "quiz_questions", "schema": SCHEMA, "strict": True}},
    )
    if reasoning_effort:
        kwargs["reasoning"] = {"effort": reasoning_effort}
    response = client.responses.create(**kwargs)
    if getattr(response, "status", "completed") != "completed":
        reason = getattr(getattr(response, "incomplete_details", None), "reason", None)
        raise GenerationError(f"The model stopped early ({reason or response.status}). Try fewer questions.")
    for item in response.output:  # a refusal comes back as content, not as an error
        for part in getattr(item, "content", None) or ():
            if getattr(part, "type", "") == "refusal":
                raise GenerationError("The model declined to write questions for this lesson.")
    try:
        return json.loads(response.output_text)["questions"]
    except (ValueError, KeyError, TypeError) as e:
        raise GenerationError("The model's reply wasn't valid quiz JSON. Try again.") from e


def generate_questions(lesson, count: int = DEFAULT_COUNT, *, api_key: str, model: str,
                       reasoning_effort: str | None = None, avoid: list[str] = (),
                       client: OpenAI | None = None) -> list[Question]:
    """Ask the model for `count` new questions about `lesson`, skipping ones in `avoid`."""
    count = max(MIN_COUNT, min(int(count), MAX_COUNT))
    text = lesson_text(lesson)
    if len(text) < 200:
        raise GenerationError("This lesson doesn't have enough content to write questions from yet.")

    prompt = f"Write {count} questions about this lesson.\n\n<lesson>\n{text}\n</lesson>"
    if avoid:
        prompt += "\n\nAlready in this quiz (don't repeat these):\n" + "\n".join(f"- {q}" for q in avoid)

    client = client or OpenAI(api_key=api_key)
    try:
        raw = _call_model(client, model=model, reasoning_effort=reasoning_effort, prompt=prompt)
    except GenerationError:
        raise
    except Exception as e:  # network, auth, rate limits: log the details, show a short reason
        logger.warning("Quiz generation failed: %s", e)
        status = getattr(e, "status_code", None)
        if status == 401:
            raise GenerationError("OpenAI rejected the API key. Check it in Settings.") from e
        if status == 429:
            raise GenerationError("OpenAI rate limit or quota reached. Try again shortly.") from e
        raise GenerationError("The request to OpenAI failed. Try again.") from e

    questions = clean(raw, avoid)[:count]
    if not questions:
        raise GenerationError("The model didn't return any usable questions. Try again.")
    return questions


def add_to_deck(deck, questions: list[Question]) -> int:
    """Append questions to a deck as question cards; returns how many were added."""
    existing = {c.front_key for c in deck.cards}
    position = max((c.position for c in deck.cards), default=-1)
    added = 0
    for q in questions:
        key = front_key(q.question)
        if key in existing:
            continue
        existing.add(key)
        position += 1
        db.session.add(DeckCard(deck_id=deck.id, position=position, front=q.question, front_key=key,
                                back="", choices=q.choices, correct=q.correct, explanation=q.explanation))
        added += 1
    return added
