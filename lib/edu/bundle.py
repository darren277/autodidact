"""Curriculum bundles: one JSON document holding a curriculum, its courses, modules, lessons
and learning objectives, with prerequisites between them. See docs/CURRICULA.md#bundles.

A bundle is how structure moves in and out of autodidact without depending on any other
tool: export a course to share it, or have an outside tool (OpenProject, notes, a script)
write a bundle and import it here.

    {"format": "autodidact.curriculum", "version": 1,
     "source": {"name": "openproject", "instance": "https://op.example.com"},
     "curriculum": {"key": "learning", "title": "...", "courses": ["anth"]},
     "courses": [{"key": "anth", "title": "...", "prerequisites": [],
                  "modules": [{"key": "m1", "title": "...",
                               "lessons": [{"key": "l1", "title": "...", "content": "Markdown",
                                            "objectives": [{"key": "o1", "statement": "...",
                                                            "blooms_level": "understand"}]}]}]}]}

Import (`import_bundle`) is idempotent. Each item's origin is recorded in `external_ref` as
(source name, source instance, "<type>:<key>"), so importing the same bundle again updates the
same rows. Fields an item leaves out are left alone, and list order sets `order`/`position`.

* **Local edits win by default.** After an import, a fingerprint of the row's imported fields
  is stored. If the row has changed since, a re-import skips it and reports a conflict;
  `overwrite=True` applies the bundle anyway.
* **Missing items:** objectives this source imported that are no longer in their lesson are
  deleted. Courses, modules and lessons are only reported, because they may carry learners'
  progress and notes.
* **Validation:** a bundle is checked completely before anything is written, and errors name
  the path ("courses[0].modules[1].title: ..."). An invalid bundle changes nothing.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from lib.edu.taxonomy import BLOOMS_LEVELS, normalize_blooms_level

FORMAT = "autodidact.curriculum"
VERSION = 1
DEFAULT_SOURCE = "bundle"

# Imported fields per entity type: bundle name -> (kind, model attribute). Kinds:
# str (optional max length), text, list (stored as a JSON string), num, int, bool, date, minutes.
FIELDS = {
    "curriculum": {"title": ("str", 200), "description": ("text",), "published": ("bool",)},
    "course": {
        "title": ("str", 100), "description": ("text",), "overview": ("text",),
        "objectives": ("list",), "requirements": ("list",), "code": ("str", 50), "credits": ("num",),
        "term": ("str", 50), "estimated_hours": ("int",), "rationale": ("text",), "published": ("bool",),
    },
    "module": {
        "title": ("str", 100), "description": ("text",), "overview": ("text",), "resources": ("text",),
        "assessment": ("text",), "learning_outcomes": ("list",), "published": ("bool",),
    },
    "lesson": {
        "title": ("str", 100), "content": ("text",), "overview": ("text",), "examples": ("text",),
        "exercises": ("text",), "difficulty": ("str", 20), "tags": ("list",),
        "estimated_minutes": ("minutes",), "start_date": ("date",), "end_date": ("date",),
        "published": ("bool",),
    },
    "learning_objective": {
        "statement": ("text",), "blooms_level": ("blooms",), "code": ("str", 50),
        "acceptance_criteria": ("text",), "estimated_minutes": ("int",),
    },
    # an exam becomes a draft quiz deck on its module (see import_bundle's owner_id)
    "exam": {"title": ("str", 200), "description": ("text",)},
}
REQUIRED = {"curriculum": "title", "course": "title", "module": "title", "lesson": "title",
            "learning_objective": "statement", "exam": "title"}
CHILDREN = {"course": [("modules", "module")], "module": [("lessons", "lesson"), ("exams", "exam")],
            "lesson": [("objectives", "learning_objective")]}
ATTRS = {("exam", "title"): "name"}  # bundle field -> model attribute, where they differ


class BundleError(ValueError):
    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("invalid curriculum bundle:\n" + "\n".join(f"  {e}" for e in self.errors))


@dataclass
class ImportResult:
    source: str
    instance: str
    dry_run: bool = False
    created: dict = field(default_factory=dict)    # entity type -> count
    updated: dict = field(default_factory=dict)
    unchanged: dict = field(default_factory=dict)
    deleted: dict = field(default_factory=dict)
    conflicts: list = field(default_factory=list)  # locally edited rows left as they are
    warnings: list = field(default_factory=list)
    curriculum_id: int | None = None
    course_ids: list = field(default_factory=list)

    def bump(self, bucket, entity_type):
        counts = getattr(self, bucket)
        counts[entity_type] = counts.get(entity_type, 0) + 1

    def summary(self):
        def fmt(d):
            return ", ".join(f"{n} {t.replace('learning_', '')}{'s' if n != 1 else ''}"
                             for t, n in d.items()) or "nothing"
        lines = [f"{'Dry run: would import' if self.dry_run else 'Imported'} from {self.source}"
                 + (f" ({self.instance})" if self.instance else ""),
                 f"  created:   {fmt(self.created)}",
                 f"  updated:   {fmt(self.updated)}",
                 f"  unchanged: {fmt(self.unchanged)}"]
        if self.deleted:
            lines.append(f"  deleted:   {fmt(self.deleted)}")
        lines += [f"  conflict: {c}" for c in self.conflicts]
        lines += [f"  warning: {w}" for w in self.warnings]
        return "\n".join(lines)


# --- validation ---------------------------------------------------------------------

def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "item"


class _Validator:
    def __init__(self):
        self.errors = []
        self.keys = {t: {} for t in FIELDS}   # type -> key -> path
        self.items = []                       # (type, key, item, path, parent key)

    def err(self, path, msg):
        self.errors.append(f"{path}: {msg}")

    def check_fields(self, entity_type, item, path):
        for name, (kind, *opts) in FIELDS[entity_type].items():
            if name not in item or item[name] is None:
                continue
            v, p = item[name], f"{path}.{name}"
            if kind in ("str", "text") and not isinstance(v, str):
                self.err(p, "must be a string")
            elif kind == "str" and opts and len(v) > opts[0]:
                self.err(p, f"longer than {opts[0]} characters")
            elif kind == "list" and not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
                self.err(p, "must be a list of strings")
            elif kind == "num" and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
                self.err(p, "must be a non-negative number")
            elif kind in ("int", "minutes") and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
                self.err(p, "must be a non-negative whole number")
            elif kind == "bool" and not isinstance(v, bool):
                self.err(p, "must be true or false")
            elif kind == "date":
                try:
                    date.fromisoformat(str(v)[:10])
                except ValueError:
                    self.err(p, "must be an ISO date (YYYY-MM-DD)")
            elif kind == "blooms":
                try:
                    normalize_blooms_level(v)
                except ValueError:
                    self.err(p, f"unknown Bloom's level {v!r} (use one of {', '.join(BLOOMS_LEVELS)})")
        child_lists = {list_name for list_name, _ in CHILDREN.get(entity_type, [])}
        allowed = {"key", "prerequisites"} | ({"courses"} if entity_type == "curriculum" else set())
        if entity_type == "exam":
            allowed.discard("prerequisites")
        for name in item:
            if name not in FIELDS[entity_type] and name not in allowed and name not in child_lists:
                self.err(f"{path}.{name}", "unknown field")
        required = REQUIRED[entity_type]
        if not (isinstance(item.get(required), str) and item[required].strip()):
            self.err(f"{path}.{required}", "required")

    def walk(self, entity_type, item, path, parent_key=None, default_key=None):
        if not isinstance(item, dict):
            self.err(path, "must be an object")
            return
        key = item.get("key", default_key)
        if not isinstance(key, (str, int)) or isinstance(key, bool) or not str(key).strip():
            self.err(f"{path}.key", "must be a non-empty string or number")
            return
        key = str(key)
        if key in self.keys[entity_type]:
            self.err(f"{path}.key", f"duplicate {entity_type.replace('_', ' ')} key {key!r} "
                                    f"(also at {self.keys[entity_type][key]})")
            return
        self.keys[entity_type][key] = path
        self.check_fields(entity_type, item, path)
        prereqs = item.get("prerequisites")
        if prereqs is not None and not (isinstance(prereqs, list)
                                        and all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in prereqs)):
            self.err(f"{path}.prerequisites", "must be a list of keys")
        self.items.append((entity_type, key, item, path, parent_key))
        for list_name, child_type in CHILDREN.get(entity_type, []):
            children = item.get(list_name, [])
            if not isinstance(children, list):
                self.err(f"{path}.{list_name}", "must be a list")
                continue
            for i, child in enumerate(children):
                title = child.get(REQUIRED[child_type], "") if isinstance(child, dict) else ""
                self.walk(child_type, child, f"{path}.{list_name}[{i}]", key, f"{key}/{_slug(title)}")

    def check_prerequisites(self):
        graph = {t: {} for t in FIELDS}
        for entity_type, key, item, path, _ in self.items:
            refs = [str(r) for r in item.get("prerequisites") or [] if isinstance(r, (str, int))]
            for r in refs:
                if r == key:
                    self.err(f"{path}.prerequisites", "an item can't require itself")
                elif r not in self.keys[entity_type]:
                    self.err(f"{path}.prerequisites", f"no {entity_type.replace('_', ' ')} with key {r!r} in this bundle")
            graph[entity_type][key] = [r for r in refs if r in self.keys[entity_type] and r != key]
        for entity_type, edges in graph.items():  # cycle check: repeatedly peel off items with no prerequisites
            pending = {k: set(v) for k, v in edges.items()}
            while True:
                free = [k for k, v in pending.items() if not v]
                if not free:
                    break
                for k in free:
                    del pending[k]
                for v in pending.values():
                    v.difference_update(free)
            if pending:
                self.err("prerequisites", f"cycle among {entity_type.replace('_', ' ')}s: "
                                          + ", ".join(sorted(pending)))


def validate(bundle):
    """The bundle's items as (type, key, item, path, parent key), in document order. Raises BundleError."""
    v = _Validator()
    if not isinstance(bundle, dict):
        raise BundleError(["bundle: must be a JSON object"])
    if bundle.get("format") != FORMAT:
        v.err("format", f"must be {FORMAT!r}")
    if bundle.get("version") != VERSION:
        v.err("version", f"must be {VERSION} (this autodidact reads version {VERSION})")
    for name in bundle:
        if name not in ("format", "version", "source", "curriculum", "courses", "exported_at"):
            v.err(name, "unknown field")
    source = bundle.get("source", {})
    if not isinstance(source, dict) or not all(isinstance(source.get(k, ""), str) for k in ("name", "instance")):
        v.err("source", 'must be {"name": "...", "instance": "..."}')
    courses = bundle.get("courses")
    if not isinstance(courses, list) or not courses:
        v.err("courses", "must be a non-empty list")
        courses = []
    for i, course in enumerate(courses):
        title = course.get("title", "") if isinstance(course, dict) else ""
        v.walk("course", course, f"courses[{i}]", default_key=_slug(title))
    cur = bundle.get("curriculum")
    if cur is not None:
        v.walk("curriculum", cur, "curriculum", default_key=_slug(cur.get("title", "")) if isinstance(cur, dict) else None)
        members = cur.get("courses") if isinstance(cur, dict) else None
        if members is not None:
            if not isinstance(members, list):
                v.err("curriculum.courses", "must be a list of course keys")
            else:
                for m in members:
                    if str(m) not in v.keys["course"]:
                        v.err("curriculum.courses", f"no course with key {m!r} in this bundle")
                if len({str(m) for m in members}) != len(members):
                    v.err("curriculum.courses", "lists a course twice")
    v.check_prerequisites()
    if v.errors:
        raise BundleError(v.errors)
    return v.items


# --- import ---------------------------------------------------------------------------

def _model(entity_type):
    from models.curriculum import Curriculum, LearningObjective
    from models.lessons import Course, Lesson, Module
    from models.quiz import Deck
    return {"curriculum": Curriculum, "course": Course, "module": Module, "lesson": Lesson,
            "learning_objective": LearningObjective, "exam": Deck}[entity_type]


def _attr(entity_type, name):
    return ATTRS.get((entity_type, name), name)


def _get(row, entity_type, name):
    """A field's current value in bundle form."""
    kind = FIELDS[entity_type][name][0]
    if kind == "minutes":
        h, m = row.estimated_time_hours, row.estimated_time_minutes
        return None if h is None and m is None else (h or 0) * 60 + (m or 0)
    value = getattr(row, _attr(entity_type, name))
    if kind == "list":
        try:
            return json.loads(value) if value else []
        except ValueError:
            return []
    if kind == "date":
        return value.date().isoformat() if value else None
    if kind == "num":
        return float(value) if value is not None else None
    return value


def _set(row, entity_type, name, value):
    kind = FIELDS[entity_type][name][0]
    if kind == "minutes":
        row.estimated_time_hours, row.estimated_time_minutes = divmod(value, 60) if value is not None else (None, None)
    elif kind == "list":
        setattr(row, name, json.dumps(value) if value is not None else None)
    elif kind == "date":
        setattr(row, name, datetime.fromisoformat(str(value)[:10]) if value else None)
    elif kind == "blooms":
        setattr(row, name, normalize_blooms_level(value))
    elif kind == "num":
        setattr(row, name, float(value) if value is not None else None)
    elif entity_type == "exam" and value is None:
        setattr(row, _attr(entity_type, name), "")
    else:
        setattr(row, _attr(entity_type, name), value)


def fingerprint(row, entity_type):
    """Hash of every importable field's current value: changes iff someone edited the row."""
    values = {name: _get(row, entity_type, name) for name in FIELDS[entity_type]}
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def _normalized(entity_type, item):
    """The item's own field values, as they'd read back from the row."""
    out = {}
    for name, (kind, *_) in FIELDS[entity_type].items():
        if name in item:
            v = item[name]
            if kind == "blooms":
                v = normalize_blooms_level(v)
            elif kind == "num" and v is not None:
                v = float(v)
            elif kind == "date" and v:
                v = str(v)[:10]
            elif kind == "list" and v is None:
                v = None
            out[name] = v
    return out


def import_bundle(bundle, *, source=None, instance=None, owner_id=None, overwrite=False, dry_run=False):
    """Create or update everything in `bundle` in one transaction. Returns an ImportResult.

    `source`/`instance` override the bundle's own "source". Raises BundleError (nothing
    written) if the bundle is invalid.
    """
    from database import db
    from lib.edu.graph import PrerequisiteCycleError, set_prerequisites
    from models.curriculum import CurriculumCourse, ExternalRef, LearningObjective

    items = validate(bundle)
    src = bundle.get("source") or {}
    source = source or src.get("name") or DEFAULT_SOURCE
    instance = instance if instance is not None else src.get("instance", "")
    result = ImportResult(source=source, instance=instance, dry_run=dry_run)
    rows = {}  # (type, key) -> row
    conflicted = set()  # (type, key) of rows left as edited here
    exams_without_owner = 0

    position = {}
    counters = {}
    for entity_type, key, _, _, parent in items:
        k = (entity_type, parent)
        counters[k] = counters.get(k, 0) + 1
        position[(entity_type, key)] = counters[k]

    try:
        for entity_type, key, item, path, parent in items:
            model = _model(entity_type)
            external_id = f"{entity_type}:{key}"
            ref = ExternalRef.lookup(source, external_id, instance)
            row = db.session.get(model, ref.entity_id) if ref is not None else None
            if ref is not None and row is None:
                result.warnings.append(f"{path}: the row imported earlier was deleted here; created again")
            values = _normalized(entity_type, item)
            if row is None and entity_type == "exam":
                if owner_id is None:
                    exams_without_owner += 1
                    continue
                import secrets
                row = model(slug=f"exam-{secrets.token_hex(4)}", kind="questions", source="manual",
                            status="draft", owner_id=owner_id, description="")
                db.session.add(row)
                apply = True
                result.bump("created", entity_type)
            elif row is None:
                row = model()
                db.session.add(row)
                apply = True
                result.bump("created", entity_type)
            elif entity_type == "exam" and not row.is_draft:
                # published: it's the teacher's quiz now, so the bundle no longer changes it
                result.bump("unchanged", entity_type)
                rows[(entity_type, key)] = row
                conflicted.add((entity_type, key))
                continue
            else:
                edited = ref.content_hash is not None and fingerprint(row, entity_type) != ref.content_hash
                differs = any(_get(row, entity_type, n) != v for n, v in values.items())
                if edited and differs and not overwrite:
                    title = getattr(row, REQUIRED[entity_type])
                    result.conflicts.append(f"{path} ({entity_type.replace('_', ' ')} {row.id} {title[:50]!r}): "
                                            "edited here since the last import; kept the local version")
                    rows[(entity_type, key)] = row
                    conflicted.add((entity_type, key))
                    continue
                apply = differs
                result.bump("updated" if differs else "unchanged", entity_type)
            if apply:
                for name, value in values.items():
                    _set(row, entity_type, name, value)
            # structure: parent and order always follow the bundle
            if entity_type == "module":
                row.course = rows[("course", parent)]
                row.order = position[(entity_type, key)]
            elif entity_type == "lesson":
                row.module = rows[("module", parent)]
                row.order = position[(entity_type, key)]
            elif entity_type == "learning_objective":
                row.lesson = rows[("lesson", parent)]
                row.order = position[(entity_type, key)]
            elif entity_type == "exam":
                row.module_id = rows[("module", parent)].id
            elif entity_type == "curriculum" and owner_id and row.owner_id is None:
                row.owner_id = owner_id
            db.session.flush()
            rows[(entity_type, key)] = row
            if ref is None:
                ref = ExternalRef(source=source, source_instance=instance, external_id=external_id,
                                  entity_type="deck" if entity_type == "exam" else entity_type)
                db.session.add(ref)
            ref.entity_id = row.id
            ref.synced_at = datetime.utcnow()

        if exams_without_owner:
            result.warnings.append(f"{exams_without_owner} exam(s) not imported: exams become draft quizzes, "
                                   "which need an owner (pass owner_id, or --owner EMAIL on the command line)")

        # prerequisites (only where the item lists them)
        for entity_type, key, item, path, _ in items:
            if "prerequisites" in item and (entity_type, key) in rows:
                wanted = [rows[(entity_type, str(r))] for r in item["prerequisites"]]
                try:
                    set_prerequisites(rows[(entity_type, key)], wanted)
                except PrerequisiteCycleError as e:
                    result.warnings.append(f"{path}.prerequisites: not changed ({e}, through links made here)")

        # curriculum membership
        cur = bundle.get("curriculum")
        if cur is not None:
            curriculum = rows[("curriculum", str(cur.get("key", _slug(cur.get("title", "")))))]
            members = cur.get("courses")
            keys = [str(m) for m in members] if members is not None else \
                [k for t, k, *_ in items if t == "course"]
            wanted = [rows[("course", k)] for k in keys]
            current = [link.course for link in curriculum.course_links]
            if current != wanted:
                curriculum.course_links = []
                db.session.flush()
                curriculum.course_links = [CurriculumCourse(course=c, position=i) for i, c in enumerate(wanted, 1)]
            result.curriculum_id = curriculum.id

        # objectives this source imported that the bundle no longer lists under a lesson
        seen = {("learning_objective", k) for t, k, *_ in items if t == "learning_objective"}
        for entity_type, key, _, path, _ in items:
            if entity_type != "lesson":
                continue
            lesson = rows[("lesson", key)]
            for obj in list(lesson.objectives):
                refs = [r for r in ExternalRef.for_entity("learning_objective", obj.id)
                        if r.source == source and r.source_instance == instance]
                if not refs or ("learning_objective", refs[0].external_id.split(":", 1)[1]) in seen:
                    continue
                if refs[0].content_hash and fingerprint(obj, "learning_objective") != refs[0].content_hash \
                        and not overwrite:
                    result.conflicts.append(f"{path}: objective {obj.id} {obj.statement[:50]!r} is no longer in "
                                            "the bundle but was edited here; kept")
                    continue
                db.session.delete(refs[0])
                lesson.objectives.remove(obj)
                db.session.delete(obj)
                result.bump("deleted", "learning_objective")

        # courses/modules/lessons this source imported before but the bundle no longer has
        seen_all = {(t, k) for t, k, *_ in items}
        for t in ("course", "module", "lesson"):
            prefix = f"{t}:"
            stale = ExternalRef.query.filter(ExternalRef.source == source, ExternalRef.source_instance == instance,
                                             ExternalRef.entity_type == t,
                                             ExternalRef.external_id.startswith(prefix)).all()
            bundle_courses = {rows[("course", k)].id for tt, k, *_ in items if tt == "course"}
            for r in stale:
                key = r.external_id[len(prefix):]
                if (t, key) in seen_all:
                    continue
                row = db.session.get(_model(t), r.entity_id)
                if row is None:
                    continue
                course_id = row.id if t == "course" else row.course_id if t == "module" else \
                    (row.module.course_id if row.module else None)
                if t == "course" or course_id in bundle_courses:
                    result.warnings.append(f"{t} {row.id} {row.title!r} (key {key!r}) is no longer in the bundle; "
                                           "left in place")

        # Fingerprints last, after every change above. A conflicted row keeps its old one,
        # so it stays a conflict on later imports until it's overwritten.
        db.session.flush()
        for (entity_type, key), row in rows.items():
            if (entity_type, key) in conflicted:
                continue
            ref = ExternalRef.lookup(source, f"{entity_type}:{key}", instance)
            if ref is not None:
                ref.content_hash = fingerprint(row, entity_type)
        result.course_ids = [rows[("course", k)].id for t, k, *_ in items if t == "course"]
        if dry_run:
            db.session.rollback()
            result.curriculum_id = None
            result.course_ids = []
        else:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return result


# --- export ---------------------------------------------------------------------------

def _export_item(row, entity_type, key):
    item = {"key": key}
    for name in FIELDS[entity_type]:
        value = _get(row, entity_type, name)
        if value not in (None, "", []):
            item[name] = value
    return item


def export_bundle(courses=None, curriculum=None, *, instance=""):
    """A bundle for the given courses (or a curriculum's courses), keyed by local ids.

    Prerequisites pointing outside the exported set are dropped (they can't be referenced).
    """
    if curriculum is not None:
        courses = curriculum.courses
    courses = list(courses or [])
    course_ids = {c.id for c in courses}
    out_courses = []
    exported = {"module": set(), "lesson": set(), "learning_objective": set()}
    for c in courses:
        for m in c.modules:
            exported["module"].add(m.id)
            for l in m.lessons:
                exported["lesson"].add(l.id)
                exported["learning_objective"].update(o.id for o in l.objectives)

    def prereqs(row, entity_type, prefix):
        ids = course_ids if entity_type == "course" else exported[entity_type]
        return [f"{prefix}{p.id}" for p in row.prerequisites if p.id in ids]

    for c in courses:
        ci = _export_item(c, "course", f"course-{c.id}")
        ci["prerequisites"] = prereqs(c, "course", "course-")
        ci["modules"] = []
        for m in sorted(c.modules, key=lambda m: (m.order or 0, m.id)):
            mi = _export_item(m, "module", f"module-{m.id}")
            mi["prerequisites"] = prereqs(m, "module", "module-")
            mi["lessons"] = []
            for l in sorted(m.lessons, key=lambda l: (l.order or 0, l.id)):
                li = _export_item(l, "lesson", f"lesson-{l.id}")
                li["prerequisites"] = prereqs(l, "lesson", "lesson-")
                li["objectives"] = []
                for o in l.objectives:
                    oi = _export_item(o, "learning_objective", f"objective-{o.id}")
                    oi["prerequisites"] = prereqs(o, "learning_objective", "objective-")
                    li["objectives"].append(oi)
                mi["lessons"].append(li)
            ci["modules"].append(mi)
        out_courses.append(ci)

    bundle = {"format": FORMAT, "version": VERSION, "source": {"name": "autodidact", "instance": instance},
              "exported_at": datetime.utcnow().replace(microsecond=0).isoformat() + "Z"}
    if curriculum is not None:
        cur = _export_item(curriculum, "curriculum", f"curriculum-{curriculum.id}")
        cur["courses"] = [f"course-{c.id}" for c in courses]
        bundle["curriculum"] = cur
    bundle["courses"] = out_courses
    return bundle
