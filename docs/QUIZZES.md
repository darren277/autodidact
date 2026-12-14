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
- **Dashboard**: "Quizzes passed" counts the decks you've finished at least once, and
  "Cards due for review" appears when any are due.

## Review (spaced repetition)

Every card you answer, in any deck, joins your review schedule. The **Review** panel (top
of Quizzes, and on Practice when something is due) starts a run through the cards due
now, most overdue first, at most 20 at a time, mixed across decks. Pair-card options
still come from each card's own deck.

The schedule is a simplified SM-2 with two grades (`lib/quiz/schedule.py`):

| Answer | Next due |
|--------|----------|
| first time right | 1 day |
| right twice in a row | 3 days |
| right again | previous interval × ease (starts at 2.5), capped at a year |
| wrong | 10 minutes; streak resets, ease −0.2 (not below 1.3) |

Only the first answer to a card in a run counts. A missed card comes back later in the
same run until you get it right, and that retry shouldn't push it out to days away.
Retired cards and decks you can no longer see drop out of the schedule.

## Generated quizzes (teacher mode)

On a lesson page in teacher mode, **Create Quiz → Generate draft quiz** asks the model
(`GPT_MODEL_ID`, with the teacher's own OpenAI key from Settings) for 5–15 multiple-choice
questions written only from that lesson's text. They land in a **draft** deck attached to
the lesson that only the teacher sees (and can try out). The editor (`/quizzes/<slug>/edit`)
lets the teacher:

- fix a question, its four options, which are correct, and the explanation;
- remove questions (ones already answered are retired, keeping history);
- generate more (the model is shown the existing questions so it doesn't repeat them);
- **Publish**, which makes the deck shared with everyone, or delete the draft.

Choose **Focus on an objective** when generating a draft or adding questions.
A focused batch uses that objective's lesson, Bloom's level and acceptance
criteria. Each new card links to the selected objective. Without a focus, the
batch covers the lesson or module and cards start unlinked. Review the
**Assesses** selection on each question. Save a link, change it or clear it
to control which objective receives mastery evidence from reviews.

The question editor uses the current form, including unsaved edits, for three
optional AI actions. **Replace question** drafts a complete item with its key.
**Draft distractors** changes only unchecked choices. Check that the existing
explanation still fits, or use **Draft explanation** to revise it separately.
Preview and apply a draft, then save that question before moving on. Undo works
until navigating away and preserves newer edits. Saving a replacement with a
new question stem retires an answered card, preserving its history, and starts
the new card with a fresh review schedule.

Teachers can keep editing a published generated deck. Saving edits or confirming
**Generate and publish** on that deck makes changes visible immediately. Decks imported from `decks/*.json`
aren't editable here; edit their files and re-import.

The request uses structured outputs (a strict JSON schema), and the result is checked
again: malformed questions, duplicate options and repeats are dropped, and a question with
more than one right answer is labelled "Select all that apply". The call can take up to a
minute, so gunicorn's `--timeout` and the ingress proxy timeouts are 120 s.

"Teacher" is the session mode toggle, as in the rest of the teacher UI; it isn't a
permission yet.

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
| `lib/quiz/schedule.py` | Spaced repetition: grading, what's due. |
| `lib/quiz/generate.py` | Questions from a lesson via the Responses API; cleaning and adding them to a deck. |
| `models/quiz.py` | `Deck`, `DeckCard`, `QuizAttempt`, `QuizAnswer`, `CardReview`. |
| `lib/quiz/runs.py` | Live run state in Redis (see below). |
| `routes/quiz.py` | Pages and the JSON API. |
| `routes/quiz_authoring.py` | Teacher tools: generate, edit, publish. |
| `templates/quiz/`, `static/js/quiz-run.js`, `static/js/quiz-edit.js`, `static/css/quiz.css` | The quiz pages. |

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
  status (`draft`/`published`), optional `owner_id` (NULL = shared), optional
  `lesson_id` / `module_id`.
- `deck_card`: front, back, `choices` + `correct` for question cards, explanation,
  `front_key` (identity across re-imports), `retired_at`.
- `quiz_attempt`: one run by a user (mode, repeats, started/finished): through a deck
  (`kind` = `deck`) or through due cards (`kind` = `review`, `deck_id` NULL).
- `card_review`: per user and card, when it's next due (interval, ease, streak, lapses).
- `quiz_answer`: every answer: card, what was given, options shown, correct?, response time.

Deleting a deck deletes its cards, attempts and answers.

The older placeholder `quiz` table (a single text field per lesson, never written by the
app) is dropped by migration 0003. If yours somehow has rows, `upgrade_db` stops with a
message instead of dropping them: export or `DELETE FROM quiz;` and run it again.
