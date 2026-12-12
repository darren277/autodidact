# Quizzes

Quiz decks, the quiz engine and answer history, merged in from the standalone
`flashcards` app (originally `smartflashcards` / `sfc`). Anki remains the tool for plain
show-and-recall cards; this is for quizzing: multiple choice, typed answers and
multi-answer questions, with missed cards coming back until they're answered correctly.

Status: engine, tables and deck import are in. Quiz pages and the API come next (live
quiz state will be kept in Redis so it works across gunicorn workers).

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

## Importing

```bash
uv run python manage.py upgrade_db          # once: creates the quiz tables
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

## Tables

- `deck`: slug, name, kind (`pairs`/`questions`), source (`json`/`manual`/`generated`),
  optional `owner_id` (NULL = shared), optional `lesson_id` / `module_id`.
- `deck_card`: front, back, `choices` + `correct` for question cards, explanation,
  `front_key` (identity across re-imports), `retired_at`.
- `quiz_attempt`: one run through a deck by a user (mode, repeats, started/finished).
- `quiz_answer`: every answer: card, what was given, options shown, correct?, response time.

Deleting a deck deletes its cards, attempts and answers.

The older `quiz` table (a single text field per lesson) is untouched for now; it goes
when the quiz pages replace it.
