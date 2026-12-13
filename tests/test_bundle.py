"""Curriculum bundles: validation, idempotent import, local-edit conflicts, export round trip."""
import copy
import json
import os

import pytest

from database import db
from lib.edu.bundle import BundleError, export_bundle, import_bundle, validate
from models.curriculum import Curriculum, ExternalRef, LearningObjective
from models.lessons import Course, Lesson, Module

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "curricula", "anthropology_intro.json")


def small():
    return {
        "format": "autodidact.curriculum", "version": 1, "source": {"name": "op", "instance": "http://op"},
        "curriculum": {"key": "cur", "title": "Learning"},
        "courses": [{
            "key": "c1", "title": "Course One", "code": "C 1", "credits": 2, "requirements": ["curiosity"],
            "modules": [{
                "key": "m1", "title": "Module A",
                "lessons": [
                    {"key": "l1", "title": "First", "content": "Hello **world**", "estimated_minutes": 90,
                     "tags": ["a"], "start_date": "2027-01-05",
                     "objectives": [{"key": "o1", "statement": "Define X", "blooms_level": "Knowledge"},
                                    {"key": "o2", "statement": "Build Y", "blooms_level": "Synthesis",
                                     "prerequisites": ["o1"]}]},
                    {"key": "l2", "title": "Second", "prerequisites": ["l1"]},
                ]}]}]}


def _errors(bundle):
    with pytest.raises(BundleError) as e:
        validate(bundle)
    return "\n".join(e.value.errors)


# --- validation -------------------------------------------------------------------------

def test_the_example_bundle_is_valid():
    with open(EXAMPLE, encoding="utf-8") as f:
        items = validate(json.load(f))
    assert sum(1 for t, *_ in items if t == "lesson") == 9


@pytest.mark.parametrize("mutate, expected", [
    (lambda b: b.update(format="other"), "format: must be"),
    (lambda b: b.update(version=2), "version: must be 1"),
    (lambda b: b["courses"][0].update(title=""), "courses[0].title: required"),
    (lambda b: b["courses"][0].update(title="x" * 101), "courses[0].title: longer than 100"),
    (lambda b: b["courses"][0].update(colour="red"), "courses[0].colour: unknown field"),
    (lambda b: b["courses"][0].update(credits="three"), "courses[0].credits: must be a non-negative number"),
    (lambda b: b["courses"][0]["modules"][0]["lessons"][1].update(key="l1"), "duplicate lesson key 'l1'"),
    (lambda b: b["courses"][0]["modules"][0]["lessons"][1].update(prerequisites=["nope"]),
     "lessons[1].prerequisites: no lesson with key 'nope'"),
    (lambda b: b["courses"][0]["modules"][0]["lessons"][0].update(prerequisites=["l2"]), "cycle among lessons: l1, l2"),
    (lambda b: b["courses"][0]["modules"][0]["lessons"][0]["objectives"][0].update(blooms_level="memorise"),
     "objectives[0].blooms_level: unknown Bloom's level 'memorise'"),
    (lambda b: b["courses"][0]["modules"][0]["lessons"][0].update(start_date="next week"), "must be an ISO date"),
    (lambda b: b["curriculum"].update(courses=["c9"]), "curriculum.courses: no course with key 'c9'"),
    (lambda b: b.update(courses=[]), "courses: must be a non-empty list"),
])
def test_validation_errors_name_the_path(mutate, expected):
    b = small()
    mutate(b)
    assert expected in _errors(b)


def test_keys_default_from_titles():
    b = small()
    del b["courses"][0]["key"], b["courses"][0]["modules"][0]["key"]
    keys = {(t, k) for t, k, *_ in validate(b)}
    assert ("course", "course-one") in keys and ("module", "course-one/module-a") in keys


# --- import ---------------------------------------------------------------------------

def _course():
    return Course.query.filter_by(title="Course One").one()


def test_import_builds_the_structure(app, clean_db):
    with app.app_context():
        r = import_bundle(small())
        assert r.created == {"course": 1, "module": 1, "lesson": 2, "learning_objective": 2, "curriculum": 1}
        c = _course()
        assert (c.code, c.credits, c.get_requirements()) == ("C 1", 2.0, ["curiosity"])
        l1, l2 = sorted(c.modules[0].lessons, key=lambda l: l.order)
        assert (l1.order, l2.order) == (1, 2) and l2.prerequisites == [l1]
        assert (l1.estimated_time_hours, l1.estimated_time_minutes) == (1, 30)
        assert l1.get_tags() == ["a"] and l1.start_date.date().isoformat() == "2027-01-05"
        o1, o2 = l1.objectives
        assert (o1.blooms_level, o2.blooms_level) == ("remember", "create")  # original names mapped
        assert o2.prerequisites == [o1]
        cur = db.session.get(Curriculum, r.curriculum_id)
        assert cur.courses == [c] and r.course_ids == [c.id]
        ref = ExternalRef.lookup("op", "lesson:l1", "http://op")
        assert (ref.entity_type, ref.entity_id) == ("lesson", l1.id) and ref.content_hash


def test_reimport_is_idempotent_and_applies_changes(app, clean_db):
    with app.app_context():
        import_bundle(small())
        r = import_bundle(small())
        assert not r.created and not r.updated and r.unchanged["lesson"] == 2
        assert Lesson.query.count() == 2 and LearningObjective.query.count() == 2

        b = small()
        b["courses"][0]["modules"][0]["lessons"][0]["title"] = "First, renamed"
        r = import_bundle(b)
        assert r.updated == {"lesson": 1} and not r.conflicts
        assert Lesson.query.filter_by(title="First, renamed").count() == 1


def test_same_keys_from_another_instance_make_separate_rows(app, clean_db):
    with app.app_context():
        import_bundle(small())
        import_bundle(small(), instance="http://other-op")
        assert Course.query.count() == 2


def test_local_edits_are_kept_unless_overwrite(app, clean_db):
    with app.app_context():
        import_bundle(small())
        lesson = Lesson.query.filter_by(title="First").one()
        lesson.content = "My own notes on this"
        db.session.commit()

        b = small()
        b["courses"][0]["modules"][0]["lessons"][0]["content"] = "Updated upstream"
        r = import_bundle(b)
        assert len(r.conflicts) == 1 and "edited here since the last import" in r.conflicts[0]
        assert db.session.get(Lesson, lesson.id).content == "My own notes on this"
        assert len(import_bundle(b).conflicts) == 1  # still a conflict next time

        r = import_bundle(b, overwrite=True)
        assert not r.conflicts and db.session.get(Lesson, lesson.id).content == "Updated upstream"
        assert not import_bundle(b).conflicts and not import_bundle(b).updated


def test_local_edit_that_matches_the_bundle_is_not_a_conflict(app, clean_db):
    with app.app_context():
        import_bundle(small())
        lesson = Lesson.query.filter_by(title="First").one()
        lesson.content = "Same as upstream"
        db.session.commit()
        b = small()
        b["courses"][0]["modules"][0]["lessons"][0]["content"] = "Same as upstream"
        r = import_bundle(b)
        assert not r.conflicts and r.unchanged["lesson"] == 2


def test_dropped_objectives_are_deleted_and_dropped_lessons_reported(app, clean_db):
    with app.app_context():
        import_bundle(small())
        lesson = Lesson.query.filter_by(title="First").one()
        mine = LearningObjective(lesson=lesson, statement="My own objective", order=9)
        db.session.add(mine); db.session.commit()

        b = small()
        lessons = b["courses"][0]["modules"][0]["lessons"]
        lessons[0]["objectives"] = lessons[0]["objectives"][:1]
        del lessons[1]
        r = import_bundle(b)
        assert r.deleted == {"learning_objective": 1}
        assert [o.statement for o in db.session.get(Lesson, lesson.id).objectives] == ["Define X", "My own objective"]
        assert any("'Second'" in w and "no longer in the bundle" in w for w in r.warnings)
        assert Lesson.query.filter_by(title="Second").count() == 1  # left in place


def test_moving_a_lesson_between_modules(app, clean_db):
    with app.app_context():
        import_bundle(small())
        b = small()
        mod = b["courses"][0]["modules"]
        mod.append({"key": "m2", "title": "Module B", "lessons": [mod[0]["lessons"].pop()]})
        import_bundle(b)
        assert Lesson.query.filter_by(title="Second").one().module.title == "Module B"


def test_dry_run_writes_nothing(app, clean_db):
    with app.app_context():
        r = import_bundle(small(), dry_run=True)
        assert r.dry_run and r.created["lesson"] == 2 and r.course_ids == []
        assert Course.query.count() == 0 and ExternalRef.query.count() == 0


def test_invalid_bundle_writes_nothing(app, clean_db):
    with app.app_context():
        b = small()
        b["courses"][0]["modules"][0]["lessons"][1]["prerequisites"] = ["ghost"]
        with pytest.raises(BundleError):
            import_bundle(b)
        assert Course.query.count() == 0


# --- export ---------------------------------------------------------------------------

def test_export_round_trips(app, clean_db):
    with app.app_context():
        with open(EXAMPLE, encoding="utf-8") as f:
            r = import_bundle(json.load(f))
        cur = db.session.get(Curriculum, r.curriculum_id)
        exported = export_bundle(curriculum=cur, instance="https://me.example")
        validate(exported)
        assert exported["source"] == {"name": "autodidact", "instance": "https://me.example"}
        lessons = [l for m in exported["courses"][0]["modules"] for l in m["lessons"]]
        assert len(lessons) == 9 and lessons[1]["prerequisites"] == [lessons[0]["key"]]
        assert lessons[2]["objectives"][1]["blooms_level"] == "create"

        # importing the export elsewhere (here: under another source) gives an equal copy
        r2 = import_bundle(copy.deepcopy(exported), source="friend")
        assert r2.created["lesson"] == 9
        again = export_bundle(curriculum=db.session.get(Curriculum, r2.curriculum_id))

        def strip(b):  # everything but the local-id keys
            s = json.dumps(b["courses"], sort_keys=True)
            for t in ("course", "module", "lesson", "objective"):
                import re
                s = re.sub(rf'"{t}-\d+"', '"K"', s)
            return s
        assert strip(again) == strip(exported)


def test_export_drops_prerequisites_outside_the_export(app, clean_db):
    with app.app_context():
        import_bundle(small())
        other = Course(title="Elsewhere"); db.session.add(other); db.session.flush()
        course = _course()
        course.prerequisites.append(other)
        db.session.commit()
        exported = export_bundle(courses=[course])
        assert exported["courses"][0]["prerequisites"] == [] and "curriculum" not in exported
        validate(exported)


# --- command line ---------------------------------------------------------------------

def test_manage_commands(app, clean_db, tmp_path, capsys):
    from manage import export_curriculum, import_curriculum
    path = tmp_path / "b.json"
    path.write_text(json.dumps(small()), encoding="utf-8")
    import_curriculum([str(path)])
    assert "created:   1 course, 1 module, 2 lessons" in capsys.readouterr().out
    with app.app_context():
        course_id = _course().id

    out = tmp_path / "out.json"
    export_curriculum(["--course", str(course_id), "-o", str(out)])
    assert json.loads(out.read_text(encoding="utf-8"))["courses"][0]["title"] == "Course One"

    bad = small(); bad["version"] = 9
    path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(SystemExit):
        import_curriculum([str(path)])
    assert "version: must be 1" in capsys.readouterr().out


def test_course_page_offers_a_bundle_download(app, client, clean_db):
    client.get("/login/dev")
    with app.app_context():
        import_bundle(small())
        course_id = _course().id
    assert f"/export_course/{course_id}.json" in client.get(f"/view_course/{course_id}").get_data(as_text=True)
    r = client.get(f"/export_course/{course_id}.json")
    assert r.headers["Content-Disposition"] == 'attachment; filename="C_1.json"'
    bundle = json.loads(r.get_data(as_text=True))
    validate(bundle)
    assert bundle["source"]["name"] == "autodidact" and bundle["courses"][0]["code"] == "C 1"
    assert client.get("/export_course/999999.json").status_code == 404
