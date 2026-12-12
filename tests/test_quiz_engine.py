"""The quiz engine (ported from the flashcards app)."""
import json

import pytest

from lib.quiz.engine import Card, FlashcardDeck

PAIRS = [Card(front=f"Q{i}", back=f"A{i}") for i in range(6)]


def test_pair_deck_options_contain_answer_once():
    deck = FlashcardDeck(PAIRS)
    deal = deck.deal()
    assert deal.card.back in deal.options.values()
    assert len(deal.options) == 5
    assert len(set(deal.options.values())) == 5
    assert deal.options[deal.correct_keys[0]] == deal.card.back


def test_correct_removes_card_incorrect_requeues():
    deck = FlashcardDeck(PAIRS)
    deal = deck.deal()
    assert deck.check(deal.correct_keys[0])["correct"]
    assert deck.stats["total_cards_in_deck"] == 5

    deal = deck.deal()
    wrong = next(k for k in deal.options if k not in deal.correct_keys)
    assert not deck.check(wrong)["correct"]
    assert deck.stats["total_cards_in_deck"] == 6  # missed card goes back in


def test_options_survive_small_remaining_deck():
    # Legacy code crashed / used dummy cards when fewer than 5 cards remained.
    deck = FlashcardDeck(PAIRS)
    while not deck.done:
        deal = deck.deal()
        assert len(deal.options) == 5
        deck.check(deal.correct_keys[0])
    assert deck.deal() is None
    assert deck.stats["completion"] == 1


def test_textbox_mode_is_case_and_space_insensitive():
    deck = FlashcardDeck([Card("Ohio", "Columbus")])
    deck.deal(multiple_choice=False)
    assert deck.check("  columbus ")["correct"]


def test_question_card_single_and_multi():
    single = Card("q", choices={"A": "x", "B": "y"}, correct=("B",), explanation="because")
    multi = Card("m", choices={"A": "x", "B": "y", "C": "z"}, correct=("A", "C"))

    deck = FlashcardDeck([single])
    deck.deal()
    r = deck.check("a")
    assert not r["correct"] and r["explanation"] == "because" and r["correct_text"] == "B: y"
    deck.deal()
    assert deck.check("y")["correct"]  # typed answer text works too

    deck = FlashcardDeck([multi])
    deck.deal()
    assert not deck.check(["A"])["correct"]
    deck.deal()
    assert deck.check(["C", "A"])["correct"]


def test_repeats():
    deck = FlashcardDeck(PAIRS[:2], n=3)
    assert deck.stats["total_cards_in_deck"] == 6


def test_check_without_deal():
    with pytest.raises(RuntimeError):
        FlashcardDeck(PAIRS).check("A")


def test_state_round_trips_through_json_mid_run():
    q = Card("q", choices={"A": "x", "B": "y"}, correct=("B",), explanation="e", id=7)
    deck = FlashcardDeck(PAIRS + [q], n=2)
    deal = deck.deal()
    wrong = next(k for k in deal.options if k not in deal.correct_keys)
    deck.check(wrong)  # a miss re-queues a copy
    deal = deck.deal()  # a card is on screen when we save

    restored = FlashcardDeck.from_state(json.loads(json.dumps(deck.to_state())))

    assert restored.stats == deck.stats
    assert restored.current.card == deck.current.card
    assert restored.current.options == deck.current.options
    assert set(restored.cards) == set(deck.cards)
    # And it keeps working: answering the saved card is scored the same way.
    result = restored.check(deal.correct_keys[0] if not deal.card.multi else list(deal.correct_keys))
    assert result["correct"]
    new_id = restored._next_id
    restored.deal()
    restored.check("not-an-option")
    assert max(restored.cards) == new_id  # ids continue, no collisions
