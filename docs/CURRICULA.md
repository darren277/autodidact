# Curricula, syllabi and learning objectives

autodidact's own model for structured learning. It works on its own: no outside tool is needed to author
curricula. Importers (OpenProject, curriculum bundle files) are optional and record what they imported in
`external_ref` (see below).

## The model

```
Curriculum ──(ordered)──> Course ──> Module ──> Lesson ──> LearningObjective
                         (= syllabus)
```

| Thing | Table | Notes |
|---|---|---|
| Curriculum | `curriculum`, `curriculum_course` | An ordered set of courses (`position`). A course can be in several curricula. |
| Syllabus | `course` | A course is a syllabus. Syllabus fields: `code`, `credits`, `term`, `estimated_hours`, `rationale` (who it's for and why). `requirements` holds free-text entry requirements ("basic algebra"). |
| Learning objective | `learning_objective` | Belongs to a lesson. `statement` (one observable outcome), `blooms_level`, `code`, `acceptance_criteria`, `estimated_minutes`, `order`. |
| Prerequisites | `course_prerequisite`, `module_prerequisite`, `lesson_prerequisite`, `objective_prerequisite` | One table per level. Each row means "the first column requires `prerequisite_id`". Self-edges are rejected by the database, cycles by `lib/edu/graph.py`. |
| Quiz card → objective | `deck_card.objective_id` | The objective a card assesses. Spaced-repetition retention on such cards is meant to feed that objective's mastery. |
| Import origin | `external_ref` | `(source, source_instance, external_id)` → `(entity_type, entity_id)`, unique per source and instance, plus `content_hash` and `synced_at`. Re-imports update rows instead of duplicating them. |

In code: `models/curriculum.py` (`Curriculum`, `CurriculumCourse`, `LearningObjective`, `ExternalRef`, the
prerequisite tables), and on `models/lessons.py`:
- `course.prerequisites`, `module.prerequisites` and `lesson.prerequisites` are lists of the same model, with
  `.dependents` as the reverse;
- `lesson.objectives` holds the objectives in order (`lesson.get_learning_objectives()` returns their
  statements).

## Bloom's taxonomy

Levels are stored in the revised taxonomy (Anderson & Krathwohl, 2001), lowest to highest:
`remember`, `understand`, `apply`, `analyze`, `evaluate`, `create`. `lib/edu/taxonomy.py`
(`normalize_blooms_level`) also accepts the original names and maps them across: Knowledge → remember,
Comprehension → understand, Application → apply, Analysis → analyze, Evaluation → evaluate,
Synthesis → create. The database refuses any other value.

## Prerequisite graphs

`lib/edu/graph.py` works with any of the four levels:

- `add_prerequisite(x, y)` records that x requires y. It's idempotent, and it refuses self-loops, cycles
  (`PrerequisiteCycleError`) and mixed kinds.
- `set_prerequisites(x, [...])` replaces the whole set. It's all or nothing, which is what the edit forms
  use.
- `topological_order(items)` puts prerequisites first. Ties keep the input order, so sort by `order` or
  `position` first.
- `learnable_next(items, done_ids)` returns the items not yet done whose prerequisites are all done.

## Where it shows up

- **Curricula** (sidebar → Curricula, `/curricula`):
  - The list shows published curricula and your own drafts, with your progress through each.
  - A curriculum's page has three parts:
    - **Learn next:** lessons whose prerequisites are all done. Those are the lesson's own prerequisites,
      its module's and its course's.
    - **A prerequisite graph of its courses:** done in green, ready in blue, waiting dashed in grey.
    - **The courses in order**, with progress and syllabus facts.
  - Teachers can create, edit and delete curricula. Editing covers title, description, published, and which
    courses it holds, in what order. Deleting keeps the courses. "Download as bundle" exports the
    curriculum.
- **Course form / page:**
  - The form has the syllabus fields, entry requirements, and a prerequisite-course picker.
  - The page has the same graph for its lessons (when any of them have prerequisites), plus the curricula it
    belongs to.
- **Module form / page:**
  - The form has a prerequisite-module picker. The picker used to receive no modules, so saving a module
    silently cleared its prerequisites; that's fixed.
  - On the page, prerequisites show in the teacher sidebar.
- **Lesson page:** objectives with a Bloom's-level badge. In teacher mode there's an **Objectives** button.
- **Objective editor** (`/lessons/<id>/objectives`, teacher mode):
  - Add, edit, reorder and delete objectives: statement, Bloom's level, code, acceptance criteria and
    minutes.
  - Pick their prerequisites among the course's other objectives; cycles are refused.
  - **Suggestions** draft objectives at a chosen Bloom's level from the lesson's content, using your own
    OpenAI key (Responses API, `lib/edu/suggest.py`). Each one has an Add button. (The lesson edit form's
    old free-text objectives, which were never saved, now link here.)
- **Quiz generation and the learning assistant:** objectives, with their levels, are part of the lesson
  context. For an exam's draft quiz, questions are generated from the whole module.
- `manage.py seed_data` seeds a syllabus with leveled objectives and a lesson prerequisite chain.

**Progress rules** (`lib/edu/progress.py`):
- A lesson is done when it's marked complete.
- A module is done when all its lessons are. An empty module doesn't hold anything up.
- A course is done when it has lessons and all of them are done. An empty course is never "done".
- Prerequisite courses outside the curriculum still count.

**Graph layout** (`lib/edu/layout.py`):
- Each item sits one column to the right of its furthest prerequisite.
- It's drawn as plain SVG on the server, with no JavaScript.

Still to come: mastery per objective from quiz retention (cards can already be linked to objectives
through `deck_card.objective_id`), and a per-user OpenProject connection with an import page.

## Migration 0005

- `lesson.learning_objectives` (a JSON list of strings) was copied into `learning_objective` rows with no
  level, then dropped.
- The JSON id lists in `lesson.prerequisites` and `module.prerequisites` became edge rows; unknown and self
  ids were skipped. Both columns were then dropped.
- `course.prerequisites` held free text, not ids, so it was renamed to `course.requirements`.
- The downgrade rebuilds the JSON columns from the rows: objective statements only, and edge ids.

## OpenProject

`manage.py import_openproject` reads a project from OpenProject (API v3) and imports it as a bundle. It
uses the same importer, so everything above applies: it's idempotent, edits made here win, and dry runs
work. Code: `lib/apis/openproject.py` (client) and `lib/edu/op_import.py` (mapping).

```bash
export OPENPROJECT_URL=https://op.example.com OPENPROJECT_API_KEY=...   # My account → Access tokens → API
uv run python manage.py import_openproject learning --dry-run --save-bundle learning.json   # look first
uv run python manage.py import_openproject learning --owner you@example.com
```

| OpenProject | autodidact |
|---|---|
| a project whose subprojects contain Modules/Lessons | a curriculum, with one course per such subproject (`--no-subprojects` imports only the project itself) |
| a project | a course (syllabus); its description becomes the course description |
| work package of type **Module** | module |
| **Lesson**, child of a Module | lesson. Description → Markdown content, estimated time → minutes, start/finish → dates. Lessons not under a Module go into an "Other lessons" module. |
| **Learning objective**, child of a Lesson | objective. Subject → statement. |
| **Exam**, child of a Module | draft quiz on the module (needs `--owner`) |
| relations precedes / follows / requires / blocks | prerequisites, between items of the same kind (a relation from a lesson to a module is skipped, with a warning) |

**Type names** are matched case-insensitively. "Objective" or "LO" also count as Learning objective, and
"Quiz" or "Test" as Exam. Work packages of other types are ignored, and the import reports how many.

**Order.** API v3 doesn't expose the order of children, so siblings are sorted by the first number in
their subject ("Lesson 1.2: …", "Module 3"), then start date, then id.

**Custom fields** are found by name, so you can add them to any OpenProject:

| On | Field name (any of) | Becomes |
|---|---|---|
| Learning objective | "Bloom's level", "Blooms level", "Bloom's category", "Blooms Category" | `blooms_level` (revised or original names; anything else is left empty, with a warning) |
| Learning objective | "Objective code", "LO code", "Code" | `code` |
| Learning objective | "Acceptance criteria" (otherwise the description is used) | `acceptance_criteria` |
| project | "Course code", "Syllabus code", "Code" | course `code` |
| project | "Credits" · "Term", "Semester" · "Study hours", "Hours", "Estimated hours" · "Rationale", "Business case", "Audience" | `credits` · `term` · `estimated_hours` · `rationale` |

Keys are `project-<id>` and `wp-<id>`, and the source is `openproject` plus the base URL, so the same
project from two OpenProject servers makes two separate copies. Prerequisites between syllabi (projects)
aren't read from OpenProject, because relations only link work packages.

The OpenProject settings are server-wide environment variables for now, and the importer is an admin
command. A per-user connection, with an import page, is planned (see
[Integrations](./features/INTEGRATIONS.md)).
