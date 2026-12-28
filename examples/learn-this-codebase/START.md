# Can an invalid edit erase earlier work?

Maps (ID 2) currently requires Intro (ID 1). Its form submits prerequisites[] values '2', '3' and 'oops'. ID 3 is an independent module. Which IDs reach set_prerequisites as replacements, and why? Rate your confidence low, medium or high.

Make your prediction before reading the code. Assume you know Python, are new to this Flask app and have two hours. No prior mastery is assumed. The goal is a small pytest contribution that protects an existing behavior.

## Your two hours

| Time | What to produce | Where to look in Autodidact at `b37b112` |
| --- | --- | --- |
| 0–20 min | A trace of submitted IDs | `routes/views/modules.py` → `_set_prerequisites_from_form` |
| 20–45 min | A drawing of a cycle check | `lib/edu/graph.py` → `add_prerequisite`, `_reaches` |
| 45–70 min | A before-and-after table | `lib/edu/graph.py` → `set_prerequisites` |
| 70–120 min | A regression test and review | `tests/test_curriculum.py` → `_nodes`, `test_set_prerequisites_is_all_or_nothing` |

The four lessons in [curriculum.json](curriculum.json) include the prompts, exercises and pass criteria. Only that file belongs in the Autodidact importer. Keep [progress.json](progress.json) beside it for tutoring.

After drafting your test in a working copy, run these focused checks from the repository root with the project's Python 3.12+ environment active. These graph tests use plain objects. You can also draft the test on paper and mark it unverified.

```sh
python -m pytest -q tests/test_curriculum.py::test_set_prerequisites_is_all_or_nothing tests/test_curriculum.py::test_failed_replacement_restores_existing_prerequisites
```

## Resume with your agent

> Use $learn-this-codebase to continue my Autodidact prerequisite course. Read curriculum.json and progress.json in the folder containing this START.md. Ask me one question at a time and wait for my prediction before explaining.
