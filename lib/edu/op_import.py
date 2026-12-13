"""OpenProject → curriculum bundle (then `lib/edu/bundle.import_bundle` does the importing).

How an OpenProject project maps onto autodidact:

| OpenProject                                  | autodidact                                   |
|----------------------------------------------|----------------------------------------------|
| project with subprojects                     | curriculum (its subprojects are its courses) |
| project (or a subproject)                    | course / syllabus                            |
| work package of type Module                  | module                                       |
| Lesson, child of a Module                    | lesson (description = Markdown content)      |
| Learning objective, child of a Lesson        | learning objective (subject = statement)     |
| Exam, child of a Module                      | draft quiz on the module (needs an owner)    |
| precedes / follows / requires / blocks       | prerequisites between items of one kind      |

* Type names are matched case-insensitively ("Learning objective", "Objective" and "LO" all
  count). Other types (Task, Milestone, ...) are ignored.
* Order within a parent comes from numbers in the subject ("Lesson 1.2: ...", "Module 3"), then
  the start date, then the id, because API v3 doesn't expose a child order.
* Custom fields are found by name, so they can be added to any OpenProject:
  - objectives: "Bloom's level" (or "Blooms level", "Bloom's category", "Blooms Category"),
    "Objective code" (or "LO code", "Code") and "Acceptance criteria". Without the last one,
    the description is used as the acceptance criteria.
  - projects (syllabus fields): "Course code" (or "Code"), "Credits", "Term" (or "Semester"),
    "Study hours" (or "Hours", "Estimated hours"), "Rationale" (or "Business case", "Audience").
* Keys are "project-<id>" and "wp-<id>", and the source is ("openproject", <base URL>), so
  re-importing the same project updates the same rows.
"""
from __future__ import annotations

import re

from lib.apis.openproject import (OpenProjectError, custom_fields_by_name, custom_value, formattable,
                                  iso_minutes, link_id)
from lib.edu.taxonomy import normalize_blooms_level

TYPE_ALIASES = {
    "module": {"module"},
    "lesson": {"lesson"},
    "objective": {"learning objective", "learningobjective", "objective", "lo"},
    "exam": {"exam", "quiz", "test"},
}
OBJECTIVE_FIELDS = {
    "blooms_level": ("bloom's level", "blooms level", "bloom's category", "blooms category", "bloom level"),
    "code": ("objective code", "lo code", "code"),
    "acceptance_criteria": ("acceptance criteria",),
}
COURSE_FIELDS = {
    "code": ("course code", "syllabus code", "code"),
    "credits": ("credits",),
    "term": ("term", "semester"),
    "estimated_hours": ("study hours", "hours", "estimated hours"),
    "rationale": ("rationale", "business case", "audience"),
}
# OpenProject relation type (read as "from <type> to") -> which end requires the other
REQUIRES = {
    "precedes": ("to", "from"), "follows": ("from", "to"),
    "requires": ("from", "to"), "required": ("to", "from"),
    "blocks": ("to", "from"), "blocked": ("from", "to"),
}
TITLE_MAX = 100


def wp_kind(wp) -> str | None:
    title = str(((wp.get("_links") or {}).get("type") or {}).get("title", "")).strip().lower()
    return next((kind for kind, names in TYPE_ALIASES.items() if title in names), None)


def _order_key(wp):
    m = re.search(r"\d+(?:\.\d+)*", wp.get("subject") or "")
    numbers = tuple(int(n) for n in m.group().split(".")) if m else (float("inf"),)
    return numbers, wp.get("startDate") or "9999", wp.get("id", 0)


def _pick(fields_by_name: dict, names) -> str | None:
    return next((fields_by_name[n] for n in names if n in fields_by_name), None)


class Converter:
    def __init__(self, client):
        self.client = client
        self.warnings: list[str] = []
        self.kind_of: dict[int, str] = {}   # work package id -> module/lesson/objective/exam

    def warn(self, msg):
        self.warnings.append(msg)

    def title(self, text, what):
        text = " ".join(str(text or "").split()) or "(untitled)"
        if len(text) > TITLE_MAX:
            self.warn(f"{what}: title shortened to {TITLE_MAX} characters")
            text = text[:TITLE_MAX - 1].rstrip() + "…"
        return text

    # --- projects ---------------------------------------------------------------------

    def course_fields(self, project) -> dict:
        try:
            names = custom_fields_by_name(self.client.project_schema())
        except OpenProjectError:
            return {}
        out = {}
        for field, aliases in COURSE_FIELDS.items():
            cf = _pick(names, aliases)
            value = custom_value(project, cf) if cf else None
            if value in (None, ""):
                continue
            if field in ("credits", "estimated_hours"):
                try:
                    number = float(str(value).replace(",", "."))
                except ValueError:
                    self.warn(f"project {project['id']}: {field} {value!r} isn't a number; ignored")
                    continue
                if number < 0:
                    continue
                value = round(number) if field == "estimated_hours" else number
            elif field in ("code", "term"):
                value = str(value)[:50]
            out[field] = value
        return out

    def course(self, project, wps) -> dict:
        by_id = {wp["id"]: wp for wp in wps}
        kinds = {wp["id"]: wp_kind(wp) for wp in wps}
        self.kind_of.update({i: k for i, k in kinds.items() if k})
        parent = {wp["id"]: link_id((wp.get("_links") or {}).get("parent")) for wp in wps}

        def children(pid, kind):
            return sorted((by_id[i] for i, p in parent.items() if p == pid and kinds[i] == kind), key=_order_key)

        item = {"key": f"project-{project['id']}",
                "title": self.title(project.get("name"), f"project {project['id']}")}
        desc = formattable(project.get("description"))
        if desc:
            item["description"] = desc
        item.update(self.course_fields(project))

        modules = sorted((wp for wp in wps if kinds[wp["id"]] == "module"), key=_order_key)
        loose = [wp for wp in wps if kinds[wp["id"]] == "lesson" and kinds.get(parent[wp["id"]]) != "module"]
        item["modules"] = [self.module(m, children(m["id"], "lesson"), children(m["id"], "exam"), children)
                           for m in modules]
        if loose:
            item["modules"].append({
                "key": f"project-{project['id']}-lessons",
                "title": "Other lessons",
                "lessons": [self.lesson(l, children(l["id"], "objective")) for l in sorted(loose, key=_order_key)],
            })
            self.warn(f"project {project['id']}: {len(loose)} lesson(s) not under a Module, put in \"Other lessons\"")
        for wp in wps:
            k, p = kinds[wp["id"]], kinds.get(parent[wp["id"]])
            if k == "objective" and p != "lesson":
                self.warn(f"#{wp['id']} {wp.get('subject')!r}: a Learning objective must be a child of a Lesson; skipped")
            elif k == "exam" and p != "module":
                self.warn(f"#{wp['id']} {wp.get('subject')!r}: an Exam must be a child of a Module; skipped")
        ignored = sum(1 for k in kinds.values() if k is None)
        if ignored:
            self.warn(f"project {project['id']}: {ignored} work package(s) of other types ignored")
        if not item["modules"]:
            self.warn(f"project {project['id']} {project.get('name')!r}: no Modules or Lessons found")
        return item

    # --- work packages ------------------------------------------------------------------

    def module(self, wp, lessons, exams, children) -> dict:
        item = {"key": f"wp-{wp['id']}", "title": self.title(wp.get("subject"), f"#{wp['id']}")}
        desc = formattable(wp.get("description"))
        if desc:
            item["description"] = desc
        item["lessons"] = [self.lesson(l, children(l["id"], "objective")) for l in lessons]
        if exams:
            item["exams"] = [{"key": f"wp-{e['id']}", "title": " ".join(str(e.get("subject") or "Exam").split())[:200],
                              **({"description": formattable(e.get("description"))}
                                 if formattable(e.get("description")) else {})}
                             for e in exams]
        return item

    def lesson(self, wp, objectives) -> dict:
        item = {"key": f"wp-{wp['id']}", "title": self.title(wp.get("subject"), f"#{wp['id']}")}
        content = formattable(wp.get("description"))
        if content:
            item["content"] = content
        minutes = iso_minutes(wp.get("estimatedTime"))
        if minutes:
            item["estimated_minutes"] = minutes
        if wp.get("startDate"):
            item["start_date"] = wp["startDate"]
        if wp.get("dueDate"):
            item["end_date"] = wp["dueDate"]
        item["objectives"] = [self.objective(o) for o in objectives]
        return item

    def objective(self, wp) -> dict:
        item = {"key": f"wp-{wp['id']}", "statement": " ".join(str(wp.get("subject") or "").split()) or "(untitled)"}
        project_id = link_id((wp.get("_links") or {}).get("project"))
        type_id = link_id((wp.get("_links") or {}).get("type"))
        names = {}
        if project_id and type_id:
            try:
                names = custom_fields_by_name(self.client.work_package_schema(project_id, type_id))
            except OpenProjectError as e:
                self.warn(f"#{wp['id']}: couldn't read its custom fields ({e})")
        for field, aliases in OBJECTIVE_FIELDS.items():
            cf = _pick(names, aliases)
            value = custom_value(wp, cf) if cf else None
            if value in (None, ""):
                continue
            if field == "blooms_level":
                try:
                    value = normalize_blooms_level(value)
                except ValueError:
                    self.warn(f"#{wp['id']}: Bloom's level {value!r} not recognised; left empty")
                    continue
            elif field == "code":
                value = str(value)[:50]
            item[field] = value
        if "acceptance_criteria" not in item and formattable(wp.get("description")):
            item["acceptance_criteria"] = formattable(wp.get("description"))
        minutes = iso_minutes(wp.get("estimatedTime"))
        if minutes:
            item["estimated_minutes"] = minutes
        return item

    # --- relations ----------------------------------------------------------------------

    def prerequisites(self, ids) -> dict[int, list[int]]:
        """{dependent wp id: [prerequisite wp ids]} among `ids`, same kind only."""
        ids = set(ids)
        seen, out = set(), {}
        for wp_id in sorted(ids):
            for rel in self.client.relations(wp_id):
                if rel.get("id") in seen:
                    continue
                seen.add(rel.get("id"))
                sides = REQUIRES.get(rel.get("type"))
                if not sides:
                    continue
                links = rel.get("_links") or {}
                ends = {"from": link_id(links.get("from")), "to": link_id(links.get("to"))}
                dependent, prerequisite = ends[sides[0]], ends[sides[1]]
                if dependent not in ids or prerequisite not in ids or dependent == prerequisite:
                    continue
                if self.kind_of.get(dependent) != self.kind_of.get(prerequisite):
                    self.warn(f"relation #{dependent} → #{prerequisite}: links a {self.kind_of.get(dependent)} "
                              f"to a {self.kind_of.get(prerequisite)}; only same-kind prerequisites are kept")
                    continue
                if prerequisite not in out.setdefault(dependent, []):
                    out[dependent].append(prerequisite)
        return out


def _walk_items(courses):
    for c in courses:
        for m in c["modules"]:
            yield m
            for l in m["lessons"]:
                yield l
                yield from l["objectives"]


def project_to_bundle(client, project_ref, *, subprojects=True):
    """(bundle, warnings) for an OpenProject project, given its id or identifier.

    A project whose subprojects hold Modules or Lessons becomes a curriculum with one course
    per such subproject (plus the project itself, if it has some too). Otherwise the project
    is a single course.
    """
    conv = Converter(client)
    root = client.project(project_ref)
    candidates = [root] + (sorted(client.subprojects(root["id"]), key=lambda p: (p.get("name") or "").lower())
                           if subprojects else [])
    courses = []
    for project in candidates:
        wps = client.work_packages(project["id"])
        if any(wp_kind(wp) in ("module", "lesson") for wp in wps):
            courses.append(conv.course(project, wps))
    if not courses:
        raise OpenProjectError(f"Project {root.get('name')!r} has no Modules or Lessons "
                               "(nor do its subprojects): nothing to import.")

    # prerequisites, by work package id, over everything in the bundle
    wp_ids = [int(i["key"][3:]) for i in _walk_items(courses) if str(i["key"]).startswith("wp-")]
    prereqs = conv.prerequisites(wp_ids)
    for item in _walk_items(courses):
        key = str(item["key"])
        if key.startswith("wp-"):
            item["prerequisites"] = [f"wp-{p}" for p in prereqs.get(int(key[3:]), [])]

    bundle = {"format": "autodidact.curriculum", "version": 1,
              "source": {"name": "openproject", "instance": client.base_url}}
    if len(courses) > 1 or courses[0]["key"] != f"project-{root['id']}":
        cur = {"key": f"project-{root['id']}", "title": conv.title(root.get("name"), "project")[:200],
               "courses": [c["key"] for c in courses]}
        desc = formattable(root.get("description"))
        if desc:
            cur["description"] = desc
        bundle["curriculum"] = cur
    bundle["courses"] = courses
    return bundle, conv.warnings
