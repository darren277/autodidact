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

- **Course form / page:** syllabus fields, entry requirements, and a prerequisite-course picker.
- **Module form / page:** a prerequisite-module picker. The picker used to receive no modules, so saving a
  module silently cleared its prerequisites; that's fixed. On the module page, prerequisites show in the
  teacher sidebar.
- **Lesson page:** objectives with a Bloom's-level badge.
- **Quiz generation and the learning assistant:** objectives, with their levels, are part of the lesson
  context.
- `manage.py seed_data` seeds a syllabus with leveled objectives and a lesson prerequisite chain.

Still to come: an objective editor (the lesson edit form has no save handler yet), curriculum pages with a
graph view and "learnable next".

## Bundles

A **curriculum bundle** is one JSON document that holds a curriculum, its courses, modules, lessons and
objectives, and the prerequisites between them. It's how structure moves in and out of autodidact without
depending on any other tool. You can export a course to share it. An outside tool (OpenProject, a notes
vault, a script) can write a bundle for autodidact to import. Code: `lib/edu/bundle.py`. Example:
`curricula/anthropology_intro.json`.

```json
{
  "format": "autodidact.curriculum", "version": 1,
  "source": {"name": "openproject", "instance": "https://op.example.com"},
  "curriculum": {"key": "learning", "title": "Learning", "courses": ["anth-101"]},
  "courses": [{
    "key": "anth-101", "title": "Introduction to Anthropology", "code": "ANTH 101", "credits": 3,
    "estimated_hours": 45, "requirements": ["None"], "prerequisites": [],
    "modules": [{
      "key": "m1", "title": "Module 1: Introduction",
      "lessons": [{
        "key": "l1.1", "title": "Lesson 1.1: What is Anthropology?", "content": "Markdown...",
        "estimated_minutes": 60, "prerequisites": [],
        "objectives": [{"key": "l1.1-a", "statement": "Define anthropology", "blooms_level": "remember",
                        "acceptance_criteria": "...", "prerequisites": []}]
      }]
    }]
  }]
}
```

**Fields.** `title` is required on everything except objectives, which need a `statement` instead. Every
other field is optional, and a field an item leaves out is left alone on import:

| Item | Fields |
|---|---|
| curriculum | `title`, `description`, `published`, `courses` (course keys, in order; default: every course in the bundle) |
| course | `title` (≤100), `description`, `overview`, `objectives` (list), `requirements` (list), `code`, `credits`, `term`, `estimated_hours`, `rationale`, `published` |
| module | `title` (≤100), `description`, `overview`, `resources`, `assessment`, `learning_outcomes` (list), `published` |
| lesson | `title` (≤100), `content` (Markdown), `overview`, `examples`, `exercises`, `difficulty`, `tags` (list), `estimated_minutes`, `start_date`, `end_date` (ISO dates), `published` |
| objective | `statement`, `blooms_level` (revised or original name), `code`, `acceptance_criteria`, `estimated_minutes` |
| exam (in a module's `exams` list) | `title` (≤200), `description` |

**Exams.** A module can list `exams`, and each becomes a **draft quiz deck** on that module. A draft is
visible only to its owner, so exams are imported only when an owner is given (`--owner EMAIL`). Without
one they're skipped with a warning. The draft starts empty. In the quiz editor, "Generate more questions
from the whole module" writes questions from every lesson in the module and its objectives, with the
exam's description leading. Re-imports update a draft's name and description. Once the quiz is published
it belongs to the teacher, and the bundle no longer changes it. Exams aren't exported.

**Keys and prerequisites.** Each item has a `key`, unique among items of its type within the bundle. If
`key` is missing, it's made from the title (a course "Intro to X" gets `intro-to-x`, and its modules get
`intro-to-x/<module title>`). Renaming an item without a key therefore makes it a new item, so give keys to
anything you'll re-import. `prerequisites` lists keys of the same type in the same bundle. Unknown keys and
cycles are errors. When an item includes `prerequisites`, its prerequisite list is replaced with exactly
that.

**Importing.**

```bash
uv run python manage.py import_curriculum bundle.json --dry-run     # what would change
uv run python manage.py import_curriculum bundle.json               # do it
uv run python manage.py import_curriculum bundle.json --overwrite   # bundle wins over edits made here
uv run python manage.py import_curriculum bundle.json --owner you@example.com   # owner of the curriculum and exam drafts
```

- **Validation first.** The whole bundle is checked before anything is written, and every error names its
  path (`courses[0].modules[1].lessons[2].title: required`). An invalid bundle changes nothing.
- **Idempotent.** Each item's origin is stored in `external_ref` as (source name, source instance,
  `<type>:<key>`), so importing the same bundle again updates the same rows. The same keys from another
  source or instance become separate rows. `--source` / `--instance` override the bundle's `source`.
- **Structure follows the bundle.** Parents and order come from the bundle: list position sets
  `order`/`position`, and moving a lesson to another module in the bundle moves it here.
- **Edits made here win by default.** After each import, a fingerprint of the row's imported fields is
  stored. If the row has been edited here since then and the bundle now says something different, the
  import keeps the local version and reports a conflict. `--overwrite` applies the bundle anyway.
- **Missing items.**
  - Objectives that this source imported earlier and that are no longer in their lesson are deleted.
    Objectives added here are never touched.
  - Courses, modules and lessons are only reported, because they can carry learners' progress and notes.
    Delete them by hand if you mean to.

**Exporting.**

- Command line:

  ```bash
  uv run python manage.py export_curriculum --course 3 [--course 4] -o anthropology.json
  uv run python manage.py export_curriculum --curriculum 2 -o learning.json
  ```

- Course page: the "Download as bundle" button (`/export_course/<id>.json`).

Exported keys are local ids (`course-3`, `lesson-17`, …). Prerequisites pointing outside the export are
dropped. Importing an export into another autodidact creates a copy there, and importing the same file
again updates that copy.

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
