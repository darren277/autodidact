"""Quiz decks from JSON files: parsing and import into the database.

A deck file (decks/<slug>.json) looks like::

    {"name": "State Capitals", "description": "...", "cards": ...}

where ``cards`` is either a pair map ``{"prompt": "answer", ...}`` or a list of question
objects::

    {"question": "...", "answers": [{"letter": "A", "answer": "..."}, ...],
     "correct": ["D"], "explanation": "..."}

More than one letter in ``correct`` makes a multi-answer question.

Optional ``"module"`` and ``"lesson"`` (titles, case-insensitive) attach the deck to a
module and/or a lesson, which is where the app offers it (lesson page, end of module,
Practice). A lesson title is looked up within the module when both are given. Titles that
don't match exactly one row are reported as warnings and left unattached. The legacy capitalised
keys (Question / Answers / Letter / Answer / Correct / Explanation) are accepted too, so
old question dumps load unchanged.

Import: ``python manage.py import_decks [folder]`` (default: decks/). Re-importing
updates cards in place (matched on front text, so their ids and answer history are
kept); cards no longer in the file are retired, and reappear if added back. The file is
the source of truth for attachments too, so re-import after creating the lessons it names.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from lib.quiz.engine import Card


# --- parsing ------------------------------------------------------------------------

def _get(d: dict, key: str, default=None):
    return d.get(key, d.get(key.capitalize(), default))


def _question_card(q: dict) -> Card:
    choices = {str(_get(a, "letter")).upper(): str(_get(a, "answer")) for a in _get(q, "answers", [])}
    correct = _get(q, "correct", [])
    if isinstance(correct, str):
        correct = [correct]
    explanation = _get(q, "explanation") or ""
    if explanation == "None":
        explanation = ""
    return Card(
        front=str(_get(q, "question")),
        choices=choices,
        correct=tuple(str(c).upper() for c in correct),
        explanation=explanation,
    )


def parse_cards(raw) -> list[Card]:
    if isinstance(raw, dict):
        return [Card(front=str(k), back=str(v)) for k, v in raw.items()]
    if isinstance(raw, list):
        return [_question_card(q) for q in raw]
    raise ValueError("'cards' must be an object (pairs) or a list (questions)")


# --- import -------------------------------------------------------------------------

@dataclass
class ImportResult:
    slug: str
    added: int = 0
    updated: int = 0
    retired: int = 0
    duplicates: int = 0
    warnings: list[str] = field(default_factory=list)


def _resolve_attachments(data: dict, result: ImportResult) -> tuple[int | None, int | None]:
    """(module_id, lesson_id) from the deck's optional "module"/"lesson" titles."""
    from sqlalchemy import func
    from models.lessons import Lesson, Module

    module_id = lesson_id = None
    module_title, lesson_title = data.get("module"), data.get("lesson")
    if module_title:
        matches = Module.query.filter(func.lower(Module.title) == str(module_title).lower()).all()
        if len(matches) == 1:
            module_id = matches[0].id
        else:
            result.warnings.append(f"module {module_title!r}: {'no match' if not matches else 'ambiguous'}")
    if lesson_title:
        q = Lesson.query.filter(func.lower(Lesson.title) == str(lesson_title).lower())
        if module_id:
            q = q.filter(Lesson.module_id == module_id)
        matches = q.all()
        if len(matches) == 1:
            lesson_id = matches[0].id
            module_id = module_id or matches[0].module_id
        else:
            result.warnings.append(f"lesson {lesson_title!r}: {'no match' if not matches else 'ambiguous'}")
    return module_id, lesson_id


def import_deck_data(slug: str, data: dict, owner_id: int | None = None, source: str = 'json') -> ImportResult:
    """Upsert one deck from its parsed JSON."""
    from database import db
    from models.quiz import Deck, DeckCard, front_key

    raw = data.get("cards", {})
    cards = parse_cards(raw)
    result = ImportResult(slug)

    deck = Deck.query.filter_by(slug=slug).first()
    if deck is None:
        deck = Deck(slug=slug, owner_id=owner_id, source=source)
        db.session.add(deck)
    deck.name = data.get("name") or slug.replace("_", " ").title()
    deck.description = data.get("description", "")
    if "subject_code" in data:      # absent: keep a code set in the app
        deck.subject_code = (str(data["subject_code"] or "").strip()[:50]) or None
    deck.kind = "pairs" if isinstance(raw, dict) else "questions"
    deck.module_id, deck.lesson_id = _resolve_attachments(data, result)
    db.session.flush()

    existing = {c.front_key: c for c in DeckCard.query.filter_by(deck_id=deck.id)}
    seen: set[str] = set()
    for position, card in enumerate(cards):
        key = front_key(card.front)
        if key in seen:
            result.duplicates += 1
            continue
        seen.add(key)
        row = existing.get(key)
        if row is None:
            row = DeckCard(deck_id=deck.id, front_key=key)
            db.session.add(row)
            result.added += 1
        else:
            result.updated += 1
        row.position = position
        row.front = card.front
        row.back = card.back
        row.choices = card.choices
        row.correct = list(card.correct) if card.is_question else None
        row.explanation = card.explanation
        row.retired_at = None

    for key, row in existing.items():
        if key not in seen and row.retired_at is None:
            row.retired_at = datetime.utcnow()
            result.retired += 1

    db.session.commit()
    return result


def import_deck_file(path: Path) -> ImportResult:
    return import_deck_data(path.stem, json.loads(path.read_text(encoding="utf-8")))


def import_decks(folder: Path) -> list[ImportResult]:
    return [import_deck_file(p) for p in sorted(Path(folder).glob("*.json"))]
