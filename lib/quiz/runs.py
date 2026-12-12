"""Live quiz runs, stored in Redis.

A run (one QuizAttempt) spans many requests, possibly served by different gunicorn
workers, so the engine's state lives in Redis rather than in process memory:

    quiz:run:<attempt id>   JSON from FlashcardDeck.to_state(), expires after RUN_TTL
    quiz:lock:<attempt id>  held while an answer is processed, so a double-submit
                            can't score the same card twice

The database keeps everything that matters long-term (the attempt and every answer);
losing a run's Redis state only means that unfinished run can't be continued.
"""
from __future__ import annotations

import json
from contextlib import contextmanager

from lib.quiz.engine import FlashcardDeck

RUN_TTL_SECONDS = 7 * 24 * 3600


class RunExpired(Exception):
    """The run's state is gone (expired, or Redis was cleared)."""


class RunBusy(Exception):
    """Another request is already processing an answer for this run."""


def _key(attempt_id) -> str:
    return f"quiz:run:{attempt_id}"


def save(r, attempt_id, deck: FlashcardDeck):
    r.set(_key(attempt_id), json.dumps(deck.to_state()), ex=RUN_TTL_SECONDS)


def load(r, attempt_id) -> FlashcardDeck:
    raw = r.get(_key(attempt_id))
    if raw is None:
        raise RunExpired()
    return FlashcardDeck.from_state(json.loads(raw))


def exists(r, attempt_id) -> bool:
    return bool(r.exists(_key(attempt_id)))


def discard(r, attempt_id):
    r.delete(_key(attempt_id))


@contextmanager
def locked(r, attempt_id, wait_seconds: float = 5):
    lock = r.lock(f"quiz:lock:{attempt_id}", timeout=15, blocking_timeout=wait_seconds)
    if not lock.acquire():
        raise RunBusy()
    try:
        yield
    finally:
        try:
            lock.release()
        except Exception:  # expired under us; nothing to release
            pass
