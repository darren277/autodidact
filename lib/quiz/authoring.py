"""Rules for editing teacher-authored quizzes, independent of HTTP and storage."""
from dataclasses import dataclass

LETTERS = ("A", "B", "C", "D")


@dataclass
class Question:
    question: str
    choices: dict[str, str]
    correct: list[str]
    explanation: str


def can_edit(deck, user, mode):
    """Teachers edit their own decks and shared published decks, except imported ones."""
    if mode != "teacher" or deck.source not in ("generated", "manual"):
        return False
    return deck.owner_id == user.id or (deck.owner_id is None and deck.status == "published")


def update_details(deck, *, name, description="", subject_code=None):
    """Omitting the subject preserves it. An explicitly blank subject clears it."""
    name = " ".join(name.split())
    if not name:
        raise ValueError("The quiz needs a name.")
    deck.name = name[:200]
    deck.description = description.strip()
    if subject_code is not None:
        deck.subject_code = subject_code.strip()[:50] or None


def edited_question(question, choices, correct, explanation=""):
    """Normalize a teacher's edit, keeping valid answer letters in display order."""
    question = " ".join(question.split())
    options = {k: " ".join(choices.get(k, "").split()) for k in LETTERS}
    if not question or not all(options.values()):
        raise ValueError("A question needs its text and all four options.")
    answers = [k for k in LETTERS if k in correct]
    if not answers:
        raise ValueError("Mark at least one option as correct.")
    return Question(question, options, answers, " ".join(explanation.split()))


def publish_draft(deck):
    """Publish once, releasing the owner's draft to all learners."""
    if not deck.is_draft:
        return False
    if not deck.active_cards():
        raise ValueError("Add at least one question before publishing.")
    deck.status, deck.owner_id = "published", None
    return True
