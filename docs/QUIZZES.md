# Quizzes

Quiz decks, the quiz engine and answer history, merged in from the standalone
`flashcards` app (originally `smartflashcards` / `sfc`). Anki remains the tool for plain
show-and-recall cards; this is for quizzing: multiple choice, typed answers and
multi-answer questions, with missed cards coming back until they're answered correctly.

## Using it

**Quizzes** in the sidebar (`/quizzes`) lists the shared decks and your own, with your
accuracy on each and any unfinished runs to continue. Start a deck in one of two modes:

- **Multiple choice**: pick an option (or press its letter key). Pair decks get options
  drawn from the other cards' answers; question decks use their own.
- **Type the answer**: case and spacing don't matter; for question cards, typing either
  the letter or the answer text works.

Multi-answer questions: select every correct option, then submit (or press Enter).
A missed card stays in the deck and gets an extra copy, so it has to be answered
correctly twice. At the end you get your score and the cards worth another look.

Decks attached to a module or lesson (see below) also show up where you'd want them:

- **End of a module**: "Take Quiz" on the module page and "Finish & Take Quiz" after
  its last lesson both go to the wrap-up page (`/module_complete/<id>`): your lesson
  progress, plus every deck attached to the module or any of its lessons.
- **Lesson page**: a "Quiz yourself" card in the sidebar for decks attached to that lesson.
- **Practice**: decks for the lessons you've started (and their modules) come first;
  until you've started any, it suggests a few shared decks.
- **Dashboard**: "Quizzes passed" counts the decks you've finished at least once.

## Deck files

One JSON file per deck in `decks/`; the file name is the deck's slug.

Prompt/answer pairs (multiple-choice options are drawn from the other cards' answers):

```json
{"name": "State Capitals", "description": "US state to capital city.",
 "cards": {"Ohio": "Columbus", "Texas": "Austin"}}
```

Questions with their own options (more than one letter in `correct` makes it multi-answer):

```json
{"name": "AWS", "cards": [
  {"question": "Which describes a named set of AWS resources in one geographical area?",
   "answers": [{"letter": "A", "answer": "Endpoint"}, {"letter": "D", "answer": "Region"}],
   "correct": ["D"], "explanation": "A region is ..."}
]}
```

The legacy capitalised keys (`Question`, `Answers`, `Letter`, `Answer`, `Correct`,
`Explanation`) load as-is, so old question dumps can be dropped in unchanged.

Attach a deck by title with optional `"module"` and `"lesson"` keys (case-insensitive):

```json
{"name": "Python Types", "module": "Python Basics", "lesson": "Variables and Data Types", "cards": {...}}
```

A lesson implies its module. If two modules have a lesson with the same title, give the
module too. A title that matches nothing, or more than one thing, leaves the deck
unattached and `import_decks` prints a warning. Attachment is re-read on every import,
so removing the keys detaches the deck.

## Importing

```bash
uv run python manage.py upgrade_db          # creates/updates the quiz tables
uv run python manage.py import_decks        # or: import_decks path/to/folder
```

Safe to re-run. Cards are matched on their front text, so editing a file updates cards
in place and keeps their ids and answer history. Cards removed from a file are retired
(hidden, history kept) and come back if re-added. Imported decks are shared (no owner).

## Code

| Path | What |
|------|------|
| `lib/quiz/engine.py` | `FlashcardDeck`, `Card`, `Deal`: dealing, option generation, scoring, re-queueing misses, stats. No Flask or DB imports. `to_state()` / `from_state()` round-trip a run through JSON. |
| `lib/quiz/decks.py` | JSON parsing and the upserting import. |
| `models/quiz.py` | `Deck`, `DeckCard`, `QuizAttempt`, `QuizAnswer`. |
| `lib/quiz/runs.py` | Live run state in Redis (see below). |
| `routes/quiz.py` | Pages and the JSON API. |
| `templates/quiz/`, `static/js/quiz-run.js`, `static/css/quiz.css` | The quiz pages. |

## Runs and the API

Each run is a `QuizAttempt` with its own URL (`/quizzes/run/<attempt id>`), so several can
be open at once and an unfinished one can be continued later. The engine's state for a
run lives in Redis (`quiz:run:<id>`, 7-day expiry), not in process memory, so any
gunicorn worker can serve the next request. Answers are processed under a per-run Redis
lock (`quiz:lock:<id>`), so a double-submit can't score a card twice. Every answer is
written to `quiz_answer` immediately; when a run finishes its Redis state is deleted and
the summary is computed from those rows. If a run's Redis state expires before it's
finished, that run can't be continued (its recorded answers are kept).

| Endpoint | |
|----------|---|
| `POST /quizzes/<slug>/start` | Form: `mode` (`buttons`/`textbox`), optional `repeats` (1-5). Redirects to the run. |
| `GET /api/quiz/<id>/card` | The card on screen (deals one if needed). |
| `POST /api/quiz/<id>/answer` | `{"answer": "B" or ["A","C"] or "typed text", "response_ms": 1234}` |

Responses: `{"card": {"question", "options": [{"key","text"}] or null, "multi"}, "done",
"stats", "result"?, "summary"?}`. Errors are `409` for an expired run (`"expired": true`),
a busy lock, or a finished run; `404` for someone else's run.

## Tables

- `deck`: slug, name, kind (`pairs`/`questions`), source (`json`/`manual`/`generated`),
  optional `owner_id` (NULL = shared), optional `lesson_id` / `module_id`.
- `deck_card`: front, back, `choices` + `correct` for question cards, explanation,
  `front_key` (identity across re-imports), `retired_at`.
- `quiz_attempt`: one run through a deck by a user (mode, repeats, started/finished).
- `quiz_answer`: every answer: card, what was given, options shown, correct?, response time.

Deleting a deck deletes its cards, attempts and answers.

The older placeholder `quiz` table (a single text field per lesson, never written by the
app) is dropped by migration 0003. If yours somehow has rows, `upgrade_db` stops with a
message instead of dropping them: export or `DELETE FROM quiz;` and run it again.
