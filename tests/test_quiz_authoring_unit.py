"""Quiz authoring decisions without Flask, a model provider or persistent storage."""
from types import SimpleNamespace

import pytest

from lib.quiz import authoring
from models.quiz import Deck, DeckCard


@pytest.mark.parametrize("mode,source,owner,status,allowed", [
    ("teacher", "generated", 4, "draft", True),
    ("teacher", "manual", None, "published", True),
    ("teacher", "manual", None, "draft", False),
    ("teacher", "generated", 9, "draft", False),
    ("teacher", "generated", 9, "published", False),
    ("teacher", "json", None, "published", False),
    ("student", "generated", 4, "draft", False),
    (None, "manual", None, "published", False),
])
def test_edit_rights(mode, source, owner, status, allowed):
    deck = Deck(source=source, owner_id=owner, status=status)
    assert authoring.can_edit(deck, SimpleNamespace(id=4), mode) is allowed


def test_edit_details_preserves_omitted_subject_and_clears_blank():
    deck = Deck(subject_code="2.3")
    authoring.update_details(deck, name="  Physics\n review ", description=" Forces  ")
    assert (deck.name, deck.description, deck.subject_code) == ("Physics review", "Forces", "2.3")
    authoring.update_details(deck, name="A" * 205, subject_code="X" * 60)
    assert deck.name == "A" * 200 and deck.subject_code == "X" * 50
    authoring.update_details(deck, name="Forces", subject_code="  ")
    assert deck.subject_code is None


def test_blank_name_does_not_partially_update_quiz():
    deck = Deck(name="Original", description="First")
    with pytest.raises(ValueError, match="needs a name"):
        authoring.update_details(deck, name=" ", description="Second")
    assert (deck.name, deck.description) == ("Original", "First")


OPTIONS = {"A": " One  choice ", "B": "Two", "C": "Three", "D": "Four"}


def test_multi_answer_edit_normalizes_spaces_and_answer_order():
    question = authoring.edited_question("  Which\n ones? ", OPTIONS, ["D", "A", "A", "Z"], "  A   and D ")
    assert question.question == "Which ones?"
    assert question.choices == OPTIONS | {"A": "One choice"}
    assert question.correct == ["A", "D"] and question.explanation == "A and D"


@pytest.mark.parametrize("prompt,options,answers,message", [
    (" ", OPTIONS, ["A"], "four options"),
    ("Why?", {}, ["A"], "four options"),
    ("Why?", OPTIONS | {"D": " "}, ["A"], "four options"),
    ("Why?", OPTIONS, [], "at least one"),
    ("Why?", OPTIONS, ["X"], "at least one"),
])
def test_question_requires_text_options_and_a_valid_answer(prompt, options, answers, message):
    with pytest.raises(ValueError, match=message):
        authoring.edited_question(prompt, options, answers)


def test_publish_requires_an_active_card_and_only_runs_once():
    deck = Deck(status="draft", owner_id=4)
    with pytest.raises(ValueError, match="at least one question"):
        authoring.publish_draft(deck)
    assert deck.is_draft and deck.owner_id == 4
    deck.cards.append(DeckCard(front="Why?"))
    assert authoring.publish_draft(deck)
    assert deck.status == "published" and deck.owner_id is None
    assert not authoring.publish_draft(deck)
