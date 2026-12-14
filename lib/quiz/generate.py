"""Generate multiple-choice questions from a lesson with the OpenAI Responses API.

Used by teachers (routes/quiz_authoring.py): questions land in a draft deck for review
before anyone else sees them. The request is stateless (``store=False``) and uses the
teacher's own API key. Output is forced into a JSON schema (structured outputs), then
checked again here, because a draft full of broken cards is worse than a short one.
"""
from __future__ import annotations

from openai import OpenAI

from database import db
from lib.generation.client import GenerationError, GenerationTask, generate_json
from lib.generation.context import avoid_section, lesson_text, module_material
from lib.quiz.authoring import LETTERS, Question
from models.quiz import DeckCard, front_key

MIN_COUNT, MAX_COUNT, DEFAULT_COUNT = 3, 15, 8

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


TASK = GenerationTask("quiz_questions", INSTRUCTIONS, SCHEMA, max_output_tokens=8192)


def clean(raw: list[dict], avoid: list[str] = ()) -> list[Question]:
    """Keep well-formed questions, dropping duplicates (of each other and of `avoid`)."""
    seen = {front_key(q) for q in avoid}
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("correct"), list):
            continue
        try:
            q = " ".join(item["question"].split())
            choices = {k: " ".join(item["choices"][k].split()) for k in LETTERS}
            correct = sorted({c.strip().upper() for c in item["correct"]})
            explanation = " ".join(item["explanation"].split())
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


def objective_focus(objective):
    if objective is None:
        return ""
    return (f"\n\nAssess this objective in every question: {objective.statement[:800]}\n"
            f"Bloom's level: {objective.blooms_level or 'unspecified'}. "
            f"Acceptance criteria: {(objective.acceptance_criteria or '')[:800]}\n"
            "Use evidence from the lesson and assess the skill at the requested level.")


def generate_questions(lesson, count: int = DEFAULT_COUNT, *, api_key: str, model: str, objective=None,
                       reasoning_effort: str | None = None, avoid: list[str] = (),
                       client: OpenAI | None = None) -> list[Question]:
    """Ask the model for `count` new questions about `lesson`, skipping ones in `avoid`."""
    count = max(MIN_COUNT, min(int(count), MAX_COUNT))
    text = lesson_text(lesson)
    if len(text) < 200:
        raise GenerationError("This lesson doesn't have enough content to write questions from yet.")

    prompt = f"Write {count} questions about this lesson.\n\n<lesson>\n{text}\n</lesson>"
    prompt += objective_focus(objective)
    prompt += avoid_section("Already in this quiz (don't repeat these):", avoid)
    raw = generate_json(TASK, prompt, api_key=api_key, model=model,
                        reasoning_effort=reasoning_effort, client=client)["questions"]
    questions = clean(raw, avoid)[:count]
    if not questions:
        raise GenerationError("The model didn't return any usable questions. Try again.")
    return questions


def add_to_deck(deck, questions: list[Question], *, objective_id=None) -> int:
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
                                objective_id=objective_id,
                                back="", choices=q.choices, correct=q.correct, explanation=q.explanation))
        added += 1
    return added
