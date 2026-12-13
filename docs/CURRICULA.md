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
graph view and "learnable next", curriculum bundle import/export, and the OpenProject importer.

## Migration 0005

- `lesson.learning_objectives` (a JSON list of strings) was copied into `learning_objective` rows with no
  level, then dropped.
- The JSON id lists in `lesson.prerequisites` and `module.prerequisites` became edge rows; unknown and self
  ids were skipped. Both columns were then dropped.
- `course.prerequisites` held free text, not ids, so it was renamed to `course.requirements`.
- The downgrade rebuilds the JSON columns from the rows: objective statements only, and edge ids.
