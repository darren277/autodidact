"""Curriculum pages, prerequisite graphs, learner progress and the objective editor."""
from types import SimpleNamespace

import pytest

from database import db
from lib.edu.graph import add_prerequisite
from lib.edu.layout import graph_view, layers
from lib.edu.progress import progress_for
from models.curriculum import Curriculum, LearningObjective
from models.lessons import Course, Lesson, Module, UserProgress
from models.user import User


# --- layout -------------------------------------------------------------------------------

def _n(i, *prereqs):
    return SimpleNamespace(id=i, title=f"Item {i}", prerequisites=list(prereqs))


def test_layers_put_items_right_of_their_furthest_prerequisite():
    a = _n(1); b = _n(2, a); c = _n(3, a, b); d = _n(4)
    assert layers([a, b, c, d]) == {1: 0, 2: 1, 3: 2, 4: 0}
    g = graph_view([a, b, c, d], href=lambda x: f"/x/{x.id}", done=lambda x: x.id == 1)
    assert len(g.nodes) == 4 and len(g.edges) == 3
    pos = {n.id: (n.x, n.y) for n in g.nodes}
    assert pos[1][0] < pos[2][0] < pos[3][0] and pos[1][0] == pos[4][0] and pos[4][1] > pos[1][1]
    assert [e.state for e in g.edges].count("met") == 2  # both edges out of item 1
    assert g.width > 3 * g.node_w


def test_no_graph_without_prerequisites():
    assert graph_view([_n(1), _n(2)], href=str) is None


def test_long_labels_are_shortened_but_kept_in_the_tooltip():
    item = SimpleNamespace(id=1, title="A" * 50, prerequisites=[])
    other = _n(2, item)
    g = graph_view([item, other], href=str)
    node = next(n for n in g.nodes if n.id == 1)
    assert len(node.label) == 28 and node.label.endswith("…") and node.title == "A" * 50


# --- data ---------------------------------------------------------------------------------

@pytest.fixture
def world(app, client, clean_db):
    """Dev user; curriculum: Intro (2 modules, 3 lessons) -> Methods (1 lesson); an outside Stats course."""
    client.get("/login/dev")
    with app.app_context():
        user = User.query.one()
        intro, methods, stats = Course(title="Intro", code="X 1"), Course(title="Methods"), Course(title="Stats")
        m1, m2 = Module(title="Basics", course=intro, order=1), Module(title="Deeper", course=intro, order=2)
        m3 = Module(title="Methods M", course=methods, order=1)
        l1 = Lesson(title="L1", module=m1, order=1); l2 = Lesson(title="L2", module=m1, order=2)
        l3 = Lesson(title="L3", module=m2, order=1); l4 = Lesson(title="L4", module=m3, order=1)
        l5 = Lesson(title="S1", module=Module(title="Stats M", course=stats), order=1)
        db.session.add_all([intro, methods, stats, l1, l2, l3, l4, l5]); db.session.flush()
        add_prerequisite(l2, l1)
        add_prerequisite(m2, m1)
        add_prerequisite(methods, intro)
        add_prerequisite(methods, stats)   # outside the curriculum
        cur = Curriculum(title="Social science", published=True, owner_id=user.id)
        cur.set_courses([intro, methods])
        other = User(sub="someone-else", email="else@example.com", name="Else")
        db.session.add_all([cur, other]); db.session.flush()
        hidden = Curriculum(title="Someone's draft", owner_id=other.id)
        db.session.add(hidden)
        db.session.commit()
        return SimpleNamespace(user=user.id, cur=cur.id, hidden=hidden.id, intro=intro.id, methods=methods.id,
                               stats=stats.id, m1=m1.id, m2=m2.id, l1=l1.id, l2=l2.id, l3=l3.id, l4=l4.id, l5=l5.id)


def _complete(app, user_id, *lesson_ids):
    with app.app_context():
        for lid in lesson_ids:
            db.session.add(UserProgress(user_id=user_id, lesson_id=lid, is_completed=True, percentage_completed=100))
        db.session.commit()


def _teacher(client):
    client.post("/toggle_mode", json={"mode": "teacher"})


# --- progress -----------------------------------------------------------------------------

def test_progress_follows_lesson_module_and_course_prerequisites(app, world):
    with app.app_context():
        user, cur = db.session.get(User, world.user), db.session.get(Curriculum, world.cur)
        p = progress_for(user, cur.courses)
        assert [l.title for l in p.learnable] == ["L1"]
        assert p.blocked_by[world.l2] == ["Lesson “L1”"]
        assert p.blocked_by[world.l3] == ["Module “Basics”"]
        assert p.blocked_by[world.l4] == ["Course “Intro”", "Course “Stats”"]
    _complete(app, world.user, world.l1, world.l2)
    with app.app_context():
        p = progress_for(db.session.get(User, world.user), db.session.get(Curriculum, world.cur).courses)
        assert [l.title for l in p.learnable] == ["L3"] and world.m1 in p.done_modules
    _complete(app, world.user, world.l3, world.l5)
    with app.app_context():
        cur = db.session.get(Curriculum, world.cur)
        p = progress_for(db.session.get(User, world.user), cur.courses)
        assert [l.title for l in p.learnable] == ["L4"]
        assert [p.course_state(c) for c in cur.courses] == ["done", "open"]
        assert p.course_counts(cur.courses[0]) == (3, 3)


def test_an_empty_course_is_never_done(app, world):
    with app.app_context():
        empty = Course(title="Nothing yet")
        db.session.add(empty); db.session.commit()
        p = progress_for(db.session.get(User, world.user), [empty])
        assert p.course_state(empty) == "open" and empty.id not in p.done_courses


# --- curriculum pages ---------------------------------------------------------------------

def test_index_lists_published_and_own_curricula(client, world):
    html = client.get("/curricula").get_data(as_text=True)
    assert "Social science" in html and "Someone&#39;s draft" not in html and "Someone's draft" not in html
    assert "0 of 4 lessons done" in html and "next: L1" in html
    assert client.get(f"/curricula/{world.hidden}").status_code == 404


def test_curriculum_page_shows_next_lessons_graph_and_courses(app, client, world):
    _complete(app, world.user, world.l1)
    html = client.get(f"/curricula/{world.cur}").get_data(as_text=True)
    assert f'href="/view_lesson/{world.l2}">L2</a>' in html            # learn next
    assert "<svg" in html and 'class="prereq-node open"' in html and 'class="prereq-node locked"' in html
    assert "X 1 · Intro" in html                                        # graph label uses the code
    assert "1 of 3 lessons done" in html and "Waiting on prerequisites" in html
    assert f'href="/view_course/{world.stats}">Stats</a>' in html       # the outside prerequisite


def test_course_page_draws_the_lesson_graph_and_links_curricula(app, client, world):
    html = client.get(f"/view_course/{world.intro}").get_data(as_text=True)
    assert "Lessons in this course and their prerequisites." in html
    assert f'href="/curricula/{world.cur}">Social science</a>' in html
    html = client.get(f"/view_course/{world.methods}").get_data(as_text=True)
    assert "<svg" not in html  # one lesson, no prerequisites: no graph


def test_teacher_creates_orders_edits_exports_and_deletes(app, client, world):
    assert client.get("/curricula/new").status_code == 403  # students can't
    _teacher(client)
    r = client.post("/curricula/new", data={
        "title": "Path", "description": "d", "published": "on",
        "courses[]": [str(world.intro), str(world.methods), str(world.stats)],
        f"position_{world.intro}": "2", f"position_{world.methods}": "3", f"position_{world.stats}": "1"})
    assert r.status_code == 302
    with app.app_context():
        cur = Curriculum.query.filter_by(title="Path").one()
        assert [c.title for c in cur.courses] == ["Stats", "Intro", "Methods"] and cur.owner_id == world.user
        cid = cur.id
    client.post(f"/curricula/{cid}/edit", data={"title": "Path 2", "courses[]": [str(world.methods)]})
    with app.app_context():
        cur = db.session.get(Curriculum, cid)
        assert (cur.title, cur.published, [c.title for c in cur.courses]) == ("Path 2", False, ["Methods"])

    assert client.post(f"/curricula/{cid}/edit", data={"title": " "}).status_code == 400
    bundle = client.get(f"/export_curriculum/{cid}.json").get_json()
    assert bundle["curriculum"]["title"] == "Path 2" and len(bundle["courses"]) == 1

    assert client.get(f"/curricula/{world.hidden}/edit").status_code == 404  # not visible at all
    client.post(f"/curricula/{cid}/delete")
    with app.app_context():
        assert db.session.get(Curriculum, cid) is None and db.session.get(Course, world.methods) is not None


def test_sidebar_links_to_curricula(client, world):
    assert 'href="/curricula"' in client.get("/curricula").get_data(as_text=True)


# --- objective editor ---------------------------------------------------------------------

def test_objective_editor_is_for_teachers(client, world):
    assert client.get(f"/lessons/{world.l1}/objectives").status_code == 403
    _teacher(client)
    assert client.get(f"/lessons/{world.l1}/objectives").status_code == 200
    assert f"/lessons/{world.l1}/objectives" in client.get(f"/view_lesson/{world.l1}").get_data(as_text=True)
    edit = client.get(f"/edit_lesson/{world.l1}").get_data(as_text=True)
    assert 'id="add-objective"' not in edit and "Edit objectives" in edit  # the unsaved free-text inputs are gone


def test_add_edit_reorder_and_delete_objectives(app, client, world):
    _teacher(client)
    url = f"/lessons/{world.l2}/objectives"
    client.post(url, data={"statement": " Define  a variable ", "blooms_level": "Knowledge", "estimated_minutes": "10"})
    client.post(url, data={"statement": "Write a loop", "blooms_level": "apply", "code": "L2-b"})
    with app.app_context():
        a, b = db.session.get(Lesson, world.l2).objectives
        assert (a.statement, a.blooms_level, a.estimated_minutes, a.order) == ("Define a variable", "remember", 10, 1)
        assert (b.code, b.order) == ("L2-b", 2)
        aid, bid = a.id, b.id

    # validation
    assert client.post(url, data={"statement": ""}).status_code == 400
    assert client.post(url, data={"statement": "x", "blooms_level": "memorise"}).status_code == 400
    assert client.post(url, data={"statement": "x", "estimated_minutes": "ten"}).status_code == 400

    # prerequisites, and a refused cycle
    client.post(f"/objectives/{bid}", data={"statement": "Write a loop", "blooms_level": "apply",
                                             "prerequisites_present": "1", "prerequisites[]": [str(aid)]})
    client.post(f"/objectives/{aid}", data={"statement": "Define a variable", "prerequisites_present": "1",
                                             "prerequisites[]": [str(bid)]}, follow_redirects=True)
    with app.app_context():
        assert [p.id for p in db.session.get(LearningObjective, bid).prerequisites] == [aid]
        assert db.session.get(LearningObjective, aid).prerequisites == []

    client.post(f"/objectives/{bid}/move", data={"direction": "up"})
    with app.app_context():
        assert [o.id for o in db.session.get(Lesson, world.l2).objectives] == [bid, aid]
    page = client.get(url).get_data(as_text=True)
    assert page.index("Write a loop") < page.index("Define a variable")

    client.post(f"/objectives/{aid}/delete")
    with app.app_context():
        assert [o.id for o in db.session.get(Lesson, world.l2).objectives] == [bid]


def test_suggestions_use_the_teachers_key(app, client, world, monkeypatch):
    _teacher(client)
    url = f"/lessons/{world.l1}/objectives/suggest"
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: None)
    r = client.post(url, data={"blooms_level": "apply"})
    assert r.status_code == 400 and "Add your OpenAI API key" in r.get_data(as_text=True)

    calls = {}

    def fake(lesson, level, count, **kw):
        calls.update(level=level, count=count, key=kw["api_key"], avoid=kw["avoid"])
        return ["Use a variable to store a name", "Calculate an average"]
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "sk-test")
    monkeypatch.setattr("lib.edu.suggest.suggest_objectives", fake)
    html = client.post(url, data={"blooms_level": "Application", "count": "2"}).get_data(as_text=True)
    assert calls == {"level": "apply", "count": 2, "key": "sk-test", "avoid": []}
    assert 'name="statement" value="Use a variable to store a name"' in html
    assert 'name="blooms_level" value="apply"' in html
    assert client.post(url, data={"blooms_level": ""}).status_code == 400


def test_suggest_objectives_against_a_fake_model():
    from lib.edu.suggest import suggest_objectives
    from lib.quiz.generate import GenerationError

    class FakeResponses:
        def __init__(self, text):
            self.text, self.kwargs = text, None

        def create(self, **kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(output_text=self.text)

    lesson = SimpleNamespace(title="Loops", module=None, overview="Repeating things in Python " * 5,
                             content="for and while loops " * 10, examples=None, exercises=None, objectives=[])
    fake = SimpleNamespace(responses=FakeResponses('{"objectives": ["Write a for loop", " write a  FOR loop ", "Trace a while loop"]}'))
    out = suggest_objectives(lesson, "apply", 3, api_key="k", model="m", avoid=["Trace a while loop"], client=fake)
    assert out == ["Write a for loop"]
    assert "Bloom's level \"apply\"" in fake.responses.kwargs["input"] and fake.responses.kwargs["store"] is False
    with pytest.raises(GenerationError, match="Bloom's level"):
        suggest_objectives(lesson, "", api_key="k", model="m", client=fake)
    bad = SimpleNamespace(responses=FakeResponses("not json"))
    with pytest.raises(GenerationError, match="wasn't valid"):
        suggest_objectives(lesson, "apply", api_key="k", model="m", client=bad)


def test_suggestion_request_uses_current_user_and_only_previews(app, client, world, monkeypatch):
    from unittest.mock import Mock

    _teacher(client)
    with app.app_context():
        sub = db.session.get(User, world.user).sub
        db.session.get(Lesson, world.l1).content = "Store a variable and use its value. " * 10
        db.session.commit()
    lookup = Mock(return_value="teacher-key")
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lookup)
    monkeypatch.setattr("routes.generation.GPT_MODEL_ID", "configured-model")
    monkeypatch.setattr("routes.generation.ASSISTANT_REASONING_EFFORT", None)
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    create = factory.return_value.responses.create
    create.return_value = SimpleNamespace(status="completed", output=[],
                                          output_text='{"objectives":["Use a variable in a sum"]}')
    url = f"/lessons/{world.l1}/objectives/suggest"
    response = client.post(url, data={"blooms_level": "apply", "model": "ignored", "api_key": "ignored"})
    assert response.status_code == 200 and b"Use a variable in a sum" in response.data
    lookup.assert_called_once_with(sub)
    assert factory.call_args.kwargs["api_key"] == "teacher-key"
    assert create.call_args.kwargs["model"] == "configured-model"
    assert "reasoning" not in create.call_args.kwargs
    create.return_value.status = "incomplete"
    response = client.post(url, data={"blooms_level": "apply"})
    assert response.status_code == 400 and b"stopped early" in response.data
    with app.app_context():
        assert LearningObjective.query.filter_by(lesson_id=world.l1).count() == 0


def test_curriculum_sequence_access_and_preview(app, client, world, monkeypatch):
    url = "/api/generation/curriculum"
    body = {"action": "sequence", "curriculum_id": world.cur, "selected": [{"id": world.methods}]}
    assert client.post(url, json=body).status_code == 403
    _teacher(client)
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: None)
    assert client.post(url, json={**body, "curriculum_id": world.hidden}).status_code == 404
    assert client.post(url, json={**body, "selected": [{"id": True}]}).status_code == 400
    assert client.post(url, json={**body, "action": "draft"}).status_code == 400
    preview = client.post(url, json=body).get_json()["suggestions"]["courses"]
    assert [c["id"] for c in preview if c["selected"]] == [world.methods]
    assert {c["id"] for c in preview[:-1]} == {world.stats, world.intro}
    with app.app_context():
        assert [c.id for c in db.session.get(Curriculum, world.cur).courses] == [world.intro, world.methods]
