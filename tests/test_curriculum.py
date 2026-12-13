"""Curricula, learning objectives, prerequisite graphs and syllabus fields."""
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from database import db
from lib.edu.graph import (PrerequisiteCycleError, add_prerequisite, learnable_next, set_prerequisites,
                           topological_order)
from lib.edu.taxonomy import BLOOMS_LEVELS, normalize_blooms_level, objective_lines
from models.curriculum import Curriculum, ExternalRef, LearningObjective
from models.lessons import Course, Lesson, Module


# --- taxonomy -------------------------------------------------------------------------

def test_blooms_levels_accept_revised_and_original_names():
    assert normalize_blooms_level("Apply") == "apply"
    assert normalize_blooms_level("Synthesis") == "create"   # moved to the top in the revision
    assert normalize_blooms_level("Evaluation") == "evaluate"
    assert normalize_blooms_level("analyse") == "analyze"
    assert normalize_blooms_level("  ") is None and normalize_blooms_level(None) is None
    with pytest.raises(ValueError):
        normalize_blooms_level("memorise")
    assert BLOOMS_LEVELS[0] == "remember" and BLOOMS_LEVELS[-1] == "create"


def test_objective_lines_from_rows_or_plain_list():
    rows = SimpleNamespace(objectives=[SimpleNamespace(statement="Explain X", blooms_level="understand"),
                                       SimpleNamespace(statement="List Y", blooms_level=None)])
    assert objective_lines(rows) == ["Explain X (Bloom's level: understand)", "List Y"]
    assert objective_lines(SimpleNamespace(get_learning_objectives=lambda: ["Z"])) == ["Z"]


# --- graph (plain objects) ------------------------------------------------------------

def _nodes(*names):
    return {n: SimpleNamespace(id=i, name=n, prerequisites=[]) for i, n in enumerate(names, 1)}


def test_add_prerequisite_refuses_cycles_and_self():
    n = _nodes("a", "b", "c")
    add_prerequisite(n["b"], n["a"])
    add_prerequisite(n["c"], n["b"])
    add_prerequisite(n["c"], n["b"])  # idempotent
    assert n["c"].prerequisites == [n["b"]]
    with pytest.raises(PrerequisiteCycleError):
        add_prerequisite(n["a"], n["c"])  # a <- b <- c <- a
    with pytest.raises(PrerequisiteCycleError):
        add_prerequisite(n["a"], n["a"])
    assert n["a"].prerequisites == []


def test_set_prerequisites_is_all_or_nothing():
    n = _nodes("a", "b", "c")
    add_prerequisite(n["b"], n["a"])
    add_prerequisite(n["a"], n["c"])
    with pytest.raises(PrerequisiteCycleError):
        set_prerequisites(n["c"], [n["b"]])  # would close c <- b <- a <- c
    assert n["c"].prerequisites == []


def test_topological_order_and_learnable_next():
    n = _nodes("intro", "methods", "theory", "capstone")
    add_prerequisite(n["theory"], n["intro"])
    add_prerequisite(n["methods"], n["intro"])
    add_prerequisite(n["capstone"], n["methods"])
    add_prerequisite(n["capstone"], n["theory"])
    items = [n["capstone"], n["theory"], n["methods"], n["intro"]]
    order = [x.name for x in topological_order(items)]
    assert order == ["intro", "theory", "methods", "capstone"]  # ties keep the input order
    assert [x.name for x in learnable_next(items, done_ids=[])] == ["intro"]
    done = [n["intro"].id, n["theory"].id]
    assert [x.name for x in learnable_next(items, done_ids=done)] == ["methods"]


# --- models ---------------------------------------------------------------------------

@pytest.fixture
def course_tree(app, clean_db):
    with app.app_context():
        course = Course(title="Anthropology", code="ANTH 101", credits=3, estimated_hours=45)
        module = Module(title="Intro", course=course)
        l1 = Lesson(title="What is anthropology?", module=module, order=1)
        l2 = Lesson(title="Research methods", module=module, order=2)
        l1.objectives = [LearningObjective(statement="Define anthropology", blooms_level="remember", order=1),
                         LearningObjective(statement="Compare its four fields", blooms_level="analyze", order=2)]
        db.session.add_all([course, module, l1, l2])
        db.session.flush()
        add_prerequisite(l2, l1)
        add_prerequisite(l1.objectives[1], l1.objectives[0])
        db.session.commit()
        yield SimpleNamespace(course=course.id, module=module.id, l1=l1.id, l2=l2.id)


def test_lesson_objectives_and_prerequisites_round_trip(app, course_tree):
    with app.app_context():
        l1, l2 = db.session.get(Lesson, course_tree.l1), db.session.get(Lesson, course_tree.l2)
        assert l1.get_learning_objectives() == ["Define anthropology", "Compare its four fields"]
        data = l1.json()["learning_objectives"]
        assert [o["blooms_level"] for o in data] == ["remember", "analyze"]
        assert data[1]["prerequisites"] == [data[0]["id"]]
        assert [p.id for p in l2.prerequisites] == [l1.id] and l1.dependents == [l2]
        assert l2.json()["prerequisites"] == [l1.id]


def test_deleting_a_lesson_removes_its_objectives_and_edges(app, course_tree):
    with app.app_context():
        db.session.delete(db.session.get(Lesson, course_tree.l1))
        db.session.commit()
        assert LearningObjective.query.count() == 0
        assert db.session.get(Lesson, course_tree.l2).prerequisites == []
        assert db.session.execute(sa.text("SELECT count(*) FROM objective_prerequisite")).scalar() == 0


def test_database_rejects_bad_blooms_level_and_self_edges(app, course_tree):
    with app.app_context():
        db.session.add(LearningObjective(lesson_id=course_tree.l1, statement="x", blooms_level="memorise"))
        with pytest.raises(sa.exc.IntegrityError):
            db.session.flush()
        db.session.rollback()
        with pytest.raises(sa.exc.IntegrityError):
            db.session.execute(sa.text("INSERT INTO lesson_prerequisite VALUES (:i, :i)"), {"i": course_tree.l1})
        db.session.rollback()


def test_curriculum_orders_courses_and_reports_internal_edges(app, clean_db):
    with app.app_context():
        intro, methods, outside = Course(title="Intro"), Course(title="Methods"), Course(title="Elsewhere")
        db.session.add_all([intro, methods, outside]); db.session.flush()
        add_prerequisite(methods, intro)
        add_prerequisite(methods, outside)  # not in the curriculum: left out of its edges
        cur = Curriculum(title="Social sciences")
        cur.set_courses([methods, intro])
        db.session.add(cur); db.session.commit()

        cur = db.session.get(Curriculum, cur.id)
        assert [c.title for c in cur.courses] == ["Methods", "Intro"]
        assert cur.json()["edges"] == [[methods.id, intro.id]]
        assert [c.title for c in topological_order(cur.courses)] == ["Intro", "Methods"]

        db.session.delete(intro); db.session.commit()  # membership row goes with the course
        assert [c.title for c in db.session.get(Curriculum, cur.id).courses] == ["Methods"]


def test_external_ref_is_unique_per_source_instance(app, clean_db):
    with app.app_context():
        db.session.add(ExternalRef(source="openproject", source_instance="http://op", external_id="42",
                                   entity_type="lesson", entity_id=7))
        db.session.add(ExternalRef(source="openproject", source_instance="http://other", external_id="42",
                                   entity_type="lesson", entity_id=8))
        db.session.commit()
        assert ExternalRef.lookup("openproject", 42, "http://op").entity_id == 7
        assert [r.entity_id for r in ExternalRef.for_entity("lesson", 8)] == [8]
        db.session.add(ExternalRef(source="openproject", source_instance="http://op", external_id="42",
                                   entity_type="lesson", entity_id=9))
        with pytest.raises(sa.exc.IntegrityError):
            db.session.flush()
        db.session.rollback()


# --- pages ----------------------------------------------------------------------------

@pytest.fixture
def logged_in(client, clean_db):
    client.get("/login/dev")
    return client


def test_lesson_view_lists_objectives_with_blooms_level(app, logged_in, course_tree):
    html = logged_in.get(f"/view_lesson/{course_tree.l1}").get_data(as_text=True)
    assert "Define anthropology" in html
    assert 'class="blooms-level blooms-analyze">Analyze</span>' in html


def test_module_form_saves_prerequisites_and_refuses_cycles(app, logged_in):
    with app.app_context():
        course = Course(title="C"); db.session.add(course); db.session.flush()
        a, b = Module(title="A", course_id=course.id), Module(title="B", course_id=course.id)
        db.session.add_all([a, b]); db.session.commit()
        ids = SimpleNamespace(course=course.id, a=a.id, b=b.id)

    form = {"title": "B", "course_id": ids.course, "prerequisites[]": [str(ids.a)]}
    html = logged_in.get(f"/edit_module/{ids.b}").get_data(as_text=True)
    assert f'<option value="{ids.a}"' in html  # the picker now lists the other modules
    logged_in.post(f"/edit_module/{ids.b}", data=form)
    with app.app_context():
        assert [m.id for m in db.session.get(Module, ids.b).prerequisites] == [ids.a]

    logged_in.post("/toggle_mode", json={"mode": "teacher"})  # the module sidebar (with prerequisites) is teacher-only
    page = logged_in.get(f"/module/{ids.b}").get_data(as_text=True)
    assert f'/module/{ids.a}">A</a>' in page

    logged_in.post(f"/edit_module/{ids.a}", data={"title": "A", "course_id": ids.course,
                                                  "prerequisites[]": [str(ids.b)]}, follow_redirects=True)
    with app.app_context():
        assert db.session.get(Module, ids.a).prerequisites == []  # refused: B already requires A


def test_course_form_saves_syllabus_fields_requirements_and_prerequisites(app, logged_in):
    with app.app_context():
        intro = Course(title="Intro", code="ANTH 100"); db.session.add(intro); db.session.commit()
        intro_id = intro.id
    logged_in.post("/create_course", data={
        "title": "Methods", "description": "d", "objectives[]": ["o"],
        "requirements[]": ["basic statistics", " "], "code": "ANTH 201", "credits": "3.5",
        "term": "Winter 2027", "estimated_hours": "60", "rationale": "For fieldworkers.",
        "prerequisite_courses[]": [str(intro_id)]})
    with app.app_context():
        c = Course.query.filter_by(title="Methods").one()
        assert (c.code, c.credits, c.term, c.estimated_hours) == ("ANTH 201", 3.5, "Winter 2027", 60)
        assert c.get_requirements() == ["basic statistics"]
        assert [p.id for p in c.prerequisites] == [intro_id]
        cid = c.id
    html = logged_in.get(f"/view_course/{cid}").get_data(as_text=True)
    assert "ANTH 201" in html and "basic statistics" in html and f'/view_course/{intro_id}">Intro</a>' in html
    edit = logged_in.get(f"/edit_course/{cid}").get_data(as_text=True)
    assert 'name="requirements[]" value="basic statistics"' in edit
    assert f'<option value="{intro_id}" selected>' in edit
