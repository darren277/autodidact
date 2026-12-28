"""OpenProject client and import, against a fake API v3 shaped like the real one."""
import json
from urllib.parse import urlparse

import pytest

from database import db
from lib.apis.openproject import (OpenProjectClient, OpenProjectError, custom_value, formattable, iso_minutes,
                                  link_id)
from lib.edu.bundle import import_bundle, validate
from lib.edu.op_import import project_to_bundle
from models.curriculum import Curriculum, ExternalRef
from models.lessons import Course, Lesson, Module
from models.quiz import Deck
from models.user import User

BASE = "http://op.test"
TYPES = {1: "Task", 8: "Module", 9: "Lesson", 10: "Exam", 11: "Learning objective"}


def project(pid, name, identifier, parent=None, description=""):
    return {"_type": "Project", "id": pid, "identifier": identifier, "name": name,
            "description": {"format": "markdown", "raw": description, "html": ""},
            "_links": {"self": {"href": f"/api/v3/projects/{pid}"},
                       "parent": {"href": f"/api/v3/projects/{parent}" if parent else None}}}


def wp(wid, subject, type_id, project_id=14, parent=None, description="", **extra):
    links = {"self": {"href": f"/api/v3/work_packages/{wid}", "title": subject},
             "type": {"href": f"/api/v3/types/{type_id}", "title": TYPES[type_id]},
             "project": {"href": f"/api/v3/projects/{project_id}"},
             "parent": {"href": f"/api/v3/work_packages/{parent}" if parent else None},
             "status": {"href": "/api/v3/statuses/1", "title": "New"}}
    links.update(extra.pop("_links", {}))
    return {"_type": "WorkPackage", "id": wid, "subject": subject,
            "description": {"format": "markdown", "raw": description, "html": ""},
            "startDate": extra.pop("startDate", None), "dueDate": extra.pop("dueDate", None),
            "estimatedTime": extra.pop("estimatedTime", None), "_links": links, **extra}


def relation(rid, rtype, frm, to):
    return {"_type": "Relation", "id": rid, "type": rtype, "lag": 0,
            "_links": {"from": {"href": f"/api/v3/work_packages/{frm}"}, "to": {"href": f"/api/v3/work_packages/{to}"}}}


def anthropology_wps():
    out = [wp(42, "Module 1: Introduction to Anthropology", 8, description="Basics."),
           wp(43, "Module 2: Cultural Anthropology - Understanding Societies and Cultures", 8),
           wp(44, "Module 3: Biological Anthropology and Human Evolution", 8)]
    lessons = {42: ["What is Anthropology?", "History and Development of Anthropology", "Research Methods in Anthropology"],
               43: ["Culture and Society", "Kinship, Family, and Social Organization", "Ritual, Religion, and Belief Systems"],
               44: ["Human Origins and Evolution", "Human Variation and Adaptation", "Primatology and Human Behavior"]}
    wid = 45
    for m, (module_id, titles) in enumerate(lessons.items(), 1):
        # listed out of order on purpose: order must come from the "Lesson m.n" numbering
        for n, title in reversed(list(enumerate(titles, 1))):
            out.append(wp(wid + n - 1, f"Lesson {m}.{n}: {title}", 9, parent=module_id,
                          description=f"Content of lesson {m}.{n}.", estimatedTime="PT1H30M",
                          startDate=f"2027-0{m}-0{n}"))
        wid += 3
    out += [wp(54 + i, f"Module {i + 1} Exam", 10, parent=42 + i, description=f"Covers module {i + 1}.")
            for i in range(3)]
    # learning objectives under lesson 1.3 (#47), with custom fields
    out += [wp(60, "Explain participant observation", 11, parent=47, description="Names two limits.",
               customField21="LO-1.3a", customField23={"format": "markdown", "raw": "Gives a field example."},
               _links={"customField20": {"href": "/api/v3/custom_options/5", "title": "Comprehension"}}),
            wp(61, "Design a small ethnographic observation", 11, parent=47,
               _links={"customField20": {"href": "/api/v3/custom_options/9", "title": "Create"}}),
            wp(62, "Misplaced objective", 11, parent=42),       # under a module: skipped
            wp(63, "Order more coffee", 1)]                      # not educational: ignored
    return out


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def json(self):
        return self._body


class FakeOpenProject:
    """Answers the handful of API v3 endpoints the importer uses, paging like the real thing."""

    def __init__(self, projects, wps, relations, schemas=None, status=200):
        self.projects, self.wps, self.relations, self.status = projects, wps, relations, status
        self.schemas = schemas or {}
        self.calls = []
        self.auth, self.headers = None, {}

    def page(self, elements, params):
        size, offset = int(params.get("pageSize", 20)), int(params.get("offset", 1))
        chunk = elements[(offset - 1) * size: offset * size]
        return {"_type": "Collection", "total": len(elements), "count": len(chunk), "pageSize": size,
                "offset": offset, "_embedded": {"elements": chunk}}

    def get(self, url, params=None, timeout=None):
        params = params or {}
        path = urlparse(url).path
        self.calls.append((path, dict(params)))
        if self.status != 200:
            return FakeResponse(self.status, {"message": "nope"})
        parts = path.strip("/").split("/")[2:]  # after api/v3
        if parts == ["projects", "schema"]:
            return FakeResponse(200, self.schemas.get("project", {}))
        if parts[0] == "projects" and len(parts) == 1:
            parent = json.loads(params["filters"])[0]["parent_id"]["values"][0]
            subs = [p for p in self.projects.values() if link_id(p["_links"]["parent"]) == int(parent)]
            return FakeResponse(200, self.page(subs, params))
        if parts[0] == "projects" and len(parts) == 2:
            p = next((p for p in self.projects.values() if str(p["id"]) == parts[1] or p["identifier"] == parts[1]), None)
            return FakeResponse(200, p) if p else FakeResponse(404, {"message": "not found"})
        if parts[0] == "projects" and parts[2] == "work_packages":
            assert params.get("filters") == "[]", "must clear the default open-only status filter"
            pid = int(parts[1])
            return FakeResponse(200, self.page([w for w in self.wps if link_id(w["_links"]["project"]) == pid], params))
        if parts[0] == "work_packages" and parts[1] == "schemas":
            return FakeResponse(200, self.schemas.get(parts[2], {}))
        if parts[0] == "work_packages" and parts[2] == "relations":
            wid = int(parts[1])
            rels = [r for r in self.relations
                    if wid in (link_id(r["_links"]["from"]), link_id(r["_links"]["to"]))]
            return FakeResponse(200, self.page(rels, params))
        return FakeResponse(404, {"message": f"no route {path}"})


def fake(**kw):
    projects = {12: project(12, "Learning", "learning"),
                13: project(13, "Math", "math-syllabus", parent=12),
                14: project(14, "Anthropology", "anthropology", parent=12, description="Intro course."),
                7: project(7, "Self Improvement", "self-improvement")}
    relations = [relation(1, "follows", 46, 45),        # 1.2 requires 1.1
                 relation(2, "precedes", 46, 47),       # 1.3 requires 1.2
                 relation(3, "requires", 61, 60),       # objective 61 requires 60
                 relation(4, "blocks", 42, 43),         # module 2 requires module 1
                 relation(5, "relates", 48, 49),        # not a prerequisite
                 relation(6, "precedes", 42, 48)]       # module -> lesson: different kinds, dropped
    schemas = {"14-11": {"customField20": {"type": "CustomOption", "name": "Bloom's level"},
                         "customField21": {"type": "String", "name": "Objective code"},
                         "customField23": {"type": "Formattable", "name": "Acceptance criteria"}},
               "project": {"customField30": {"type": "String", "name": "Course code"},
                           "customField31": {"type": "Float", "name": "Credits"}}}
    projects[14]["customField30"] = "ANTH 101"
    projects[14]["customField31"] = 3
    session = FakeOpenProject(projects, kw.pop("wps", anthropology_wps()), relations, schemas, **kw)
    return OpenProjectClient(BASE, "secret", session=session, page_size=5), session


# --- client -----------------------------------------------------------------------------

def test_helpers():
    assert iso_minutes("PT1H30M") == 90 and iso_minutes("P1DT2H") == 1560 and iso_minutes(None) is None
    assert iso_minutes("PT0S") is None and iso_minutes("garbage") is None
    assert link_id({"href": "/api/v3/work_packages/42"}) == 42 and link_id({"href": None}) is None
    assert formattable({"format": "markdown", "raw": ""}) is None and formattable({"raw": "x"}) == "x"
    res = {"customField1": "plain", "_links": {"customField2": {"href": "/x/1", "title": "Opt"},
                                              "customField3": [{"title": "A"}, {"title": "B"}],
                                              "customField4": {"href": None}}}
    assert [custom_value(res, f"customField{i}") for i in range(1, 6)] == ["plain", "Opt", "A, B", None, None]


def test_client_pages_and_authenticates():
    client, session = fake()
    assert session.auth == ("apikey", "secret")
    wps = client.work_packages(14)
    assert len(wps) == len(anthropology_wps()) == 19  # over 4 pages of 5
    assert [c[1]["offset"] for c in session.calls if c[0].endswith("/work_packages")] == [1, 2, 3, 4]


@pytest.mark.parametrize("status, message", [(401, "refused the API key"), (404, "Not found"), (500, "error 500")])
def test_client_errors_are_readable(status, message):
    client, _ = fake(status=status)
    with pytest.raises(OpenProjectError, match=message):
        client.project("learning")


def test_client_needs_url_and_key():
    with pytest.raises(OpenProjectError, match="OPENPROJECT_URL"):
        OpenProjectClient("", "k")
    with pytest.raises(OpenProjectError, match="OPENPROJECT_API_KEY"):
        OpenProjectClient(BASE, None)


# --- conversion -------------------------------------------------------------------------

def test_parent_project_becomes_a_curriculum_of_its_subprojects():
    client, _ = fake()
    bundle, warnings = project_to_bundle(client, "learning")
    validate(bundle)
    assert bundle["source"] == {"name": "openproject", "instance": BASE}
    assert bundle["curriculum"] == {"key": "project-12", "title": "Learning", "courses": ["project-14"]}  # Math is empty
    course = bundle["courses"][0]
    assert (course["title"], course["code"], course["credits"], course["description"]) == \
           ("Anthropology", "ANTH 101", 3.0, "Intro course.")
    modules = course["modules"]
    assert [m["key"] for m in modules] == ["wp-42", "wp-43", "wp-44"]
    assert modules[1]["prerequisites"] == ["wp-42"]                            # from "blocks"
    lessons = modules[0]["lessons"]
    assert [l["title"][:10] for l in lessons] == ["Lesson 1.1", "Lesson 1.2", "Lesson 1.3"]  # numbered order
    assert lessons[0]["content"] == "Content of lesson 1.1." and lessons[0]["estimated_minutes"] == 90
    assert lessons[1]["prerequisites"] == ["wp-45"] and lessons[2]["prerequisites"] == ["wp-46"]
    o1, o2 = lessons[2]["objectives"]
    assert o1 == {"key": "wp-60", "statement": "Explain participant observation", "blooms_level": "understand",
                  "code": "LO-1.3a", "acceptance_criteria": "Gives a field example.", "prerequisites": []}
    assert o2["blooms_level"] == "create" and o2["prerequisites"] == ["wp-60"]
    assert modules[0]["exams"] == [{"key": "wp-54", "title": "Module 1 Exam", "description": "Covers module 1."}]
    text = "\n".join(warnings)
    assert "#62 'Misplaced objective': a Learning objective must be a child of a Lesson" in text
    assert "1 work package(s) of other types ignored" in text
    assert "relation #48 → #42: links a lesson to a module" in text


def test_a_single_project_becomes_one_course():
    client, _ = fake()
    bundle, _ = project_to_bundle(client, "anthropology")
    assert "curriculum" not in bundle and bundle["courses"][0]["key"] == "project-14"


def test_lessons_outside_modules_are_grouped_and_long_titles_shortened():
    wps = [wp(70, "Lesson 1: " + "x" * 120, 9), wp(71, "Lesson 2: loose", 9)]
    client, _ = fake(wps=wps)
    bundle, warnings = project_to_bundle(client, "anthropology")
    module = bundle["courses"][0]["modules"][0]
    assert module["title"] == "Other lessons" and [l["key"] for l in module["lessons"]] == ["wp-70", "wp-71"]
    assert len(module["lessons"][0]["title"]) == 100 and module["lessons"][0]["title"].endswith("…")
    assert any("title shortened" in w for w in warnings)
    validate(bundle)


def test_nothing_to_import_is_an_error():
    client, _ = fake(wps=[wp(80, "Buy milk", 1, project_id=7)])
    with pytest.raises(OpenProjectError, match="no Modules or Lessons"):
        project_to_bundle(client, "self-improvement")


# --- import -----------------------------------------------------------------------------

def test_import_and_reimport(app, clean_db):
    with app.app_context():
        owner = User(sub="dev-owner", email="owner@example.com", name="Owner")
        db.session.add(owner); db.session.commit()
        client, _ = fake()
        bundle, _ = project_to_bundle(client, "learning")
        r = import_bundle(bundle, owner_id=owner.id)
        assert r.created == {"course": 1, "module": 3, "lesson": 9, "learning_objective": 2, "exam": 3, "curriculum": 1}
        cur = db.session.get(Curriculum, r.curriculum_id)
        assert cur.owner_id == owner.id and [c.title for c in cur.courses] == ["Anthropology"]
        exam = Deck.query.filter_by(name="Module 1 Exam").one()
        assert (exam.status, exam.owner_id, exam.module.title[:8], exam.description) == \
               ("draft", owner.id, "Module 1", "Covers module 1.")
        assert ExternalRef.lookup("openproject", "exam:wp-54", BASE).entity_type == "deck"
        l13 = Lesson.query.filter(Lesson.title.startswith("Lesson 1.3")).one()
        assert [p.title[:10] for p in l13.prerequisites] == ["Lesson 1.2"]

        again, _ = project_to_bundle(fake()[0], "learning")
        r = import_bundle(again, owner_id=owner.id)
        assert not r.created and not r.updated and Deck.query.count() == 3

        exam.status, exam.owner_id = "published", None   # a published quiz is the teacher's now
        db.session.commit()
        again["courses"][0]["modules"][0]["exams"][0]["title"] = "Renamed upstream"
        import_bundle(again, owner_id=owner.id)
        assert db.session.get(Deck, exam.id).name == "Module 1 Exam"


def test_exams_need_an_owner(app, clean_db):
    with app.app_context():
        bundle, _ = project_to_bundle(fake()[0], "anthropology")
        r = import_bundle(bundle)
        assert "exam" not in r.created and Deck.query.count() == 0
        assert any("3 exam(s) not imported" in w for w in r.warnings)


def test_module_exam_draft_can_generate_from_the_whole_module(app, client, clean_db, monkeypatch):
    from lib.quiz import generate
    client.get("/login/dev")
    client.post("/toggle_mode", json={"mode": "teacher"})
    with app.app_context():
        user = User.query.one()
        bundle, _ = project_to_bundle(fake()[0], "anthropology")
        import_bundle(bundle, owner_id=user.id)
        exam = Deck.query.filter_by(name="Module 1 Exam").one()
        slug = exam.slug

    seen = {}

    def fake_generate(material, count, user, avoid=(), objective=None):
        assert objective is None
        seen["text"] = generate.lesson_text(material)
        return [generate.Question("Q?", {k: k for k in generate.LETTERS}, ["A"], "because")]
    monkeypatch.setattr("routes.quiz_authoring._generate", fake_generate)

    page = client.get(f"/quizzes/{slug}/edit").get_data(as_text=True)
    assert "more questions from the whole module" in page
    client.post(f"/quizzes/{slug}/generate", data={"count": 5})
    assert "Covers module 1." in seen["text"]                 # the exam's description leads
    assert "### Lesson 1.3: Research Methods" in seen["text"]  # every lesson of the module
    assert "Explain participant observation (Bloom's level: understand)" in seen["text"]
    with app.app_context():
        assert len(db.session.get(Deck, exam.id).active_cards()) == 1


def test_manage_import_openproject(app, clean_db, monkeypatch, tmp_path, capsys):
    import manage
    monkeypatch.setattr("lib.apis.openproject.requests.Session", lambda: fake()[1])
    monkeypatch.setattr("settings.OPENPROJECT_API_KEY", "secret")
    saved = tmp_path / "op.json"
    manage.import_openproject(["learning", "--url", BASE, "--dry-run", "--save-bundle", str(saved)])
    out = capsys.readouterr().out
    assert "Dry run: would import from openproject (http://op.test)" in out
    assert "warning: 3 exam(s) not imported" in out and "Misplaced objective" in out
    validate(json.loads(saved.read_text(encoding="utf-8")))
    with app.app_context():
        assert Course.query.count() == 0

    with pytest.raises(SystemExit):
        manage.import_openproject(["learning", "--url", BASE, "--owner", "nobody@example.com"])
    assert "No user with email 'nobody@example.com'" in capsys.readouterr().out
