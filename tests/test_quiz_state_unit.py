"""Quiz inputs and run persistence without an app, database or Redis server."""
from unittest.mock import Mock

import pytest

from lib.quiz import runs
from lib.quiz.decks import parse_cards
from lib.quiz.engine import FlashcardDeck


def test_legacy_question_and_multiple_choice_normalization():
    one, many = parse_cards([
        {"Question": "One?", "Answers": [{"Letter": "a", "Answer": 1}],
         "Correct": "a", "Explanation": "None"},
        {"question": "Both?", "answers": [{"letter": "a", "answer": "Yes"},
                                         {"letter": "B", "answer": "Also yes"}],
         "correct": ["a", "b"], "explanation": "Both apply."},
    ])
    assert one.choices == {"A": "1"} and one.correct == ("A",) and one.explanation == ""
    assert many.multi and many.correct == ("A", "B") and many.explanation == "Both apply."


def test_invalid_deck_container():
    with pytest.raises(ValueError, match="cards"):
        parse_cards("invalid")


def test_saved_run_restores_the_same_question_and_options():
    store = Mock()
    deck = FlashcardDeck(parse_cards({"One": 1, "Two": 2, "Three": 3}))
    original = deck.deal()
    runs.save(store, "attempt", deck)
    key, value = store.set.call_args.args
    assert key == "quiz:run:attempt" and store.set.call_args.kwargs["ex"] == 7 * 86400
    store.get.return_value = value.encode()
    store.exists.return_value = 1
    assert runs.exists(store, "attempt")
    restored = runs.load(store, "attempt")
    assert restored.current == original
    runs.discard(store, "attempt")
    store.delete.assert_called_once_with(key)
    store.get.return_value = None
    with pytest.raises(runs.RunExpired):
        runs.load(store, "attempt")


def test_busy_run_does_not_release_another_requests_lock():
    store = Mock()
    lock = store.lock.return_value
    lock.acquire.return_value = False
    with pytest.raises(runs.RunBusy):
        with runs.locked(store, "same"):
            pytest.fail("A competing answer should not be processed")
    lock.release.assert_not_called()


def test_failed_answer_releases_lock_and_preserves_original_error():
    store = Mock()
    lock = store.lock.return_value
    lock.release.side_effect = RuntimeError("lock expired")
    with pytest.raises(ValueError, match="bad answer"):
        with runs.locked(store, "same"):
            raise ValueError("bad answer")
    lock.release.assert_called_once()
