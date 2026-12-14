"""Teacher tools for generated quizzes: generate from a lesson, review, edit, publish.

    POST /lessons/<id>/quizzes/generate          new draft deck from the lesson (form: count)
    GET  /quizzes/<slug>/edit                    the editor
    POST /quizzes/<slug>/edit                    rename / describe
    POST /quizzes/<slug>/cards/<card id>         save a question
    POST /quizzes/<slug>/cards/<card id>/remove  remove a question
    POST /quizzes/<slug>/generate                add more generated questions (form: count)
    POST /quizzes/<slug>/publish                 share with everyone
    POST /quizzes/<slug>/delete                  throw a draft away

A generated deck starts as a draft owned by the teacher (only they see it, and can try it
out like any deck). Publishing makes it shared (no owner). Teachers can keep editing
published generated decks; decks imported from decks/*.json are edited in their files instead.

"Teacher" is the session's mode toggle, the same switch the rest of the teacher UI uses.
"""
import secrets
from datetime import datetime

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import func

from database import db
from lib.quiz import generate
from lib.quiz.revision import revise_question
from lib.quiz.authoring import LETTERS, can_edit, edited_question, publish_draft, update_details
from lib.generation.client import GenerationError
from models.quiz import Deck, DeckCard, QuizAnswer, front_key
from models.user import User
from routes.generation import generation_options

bp = Blueprint('quiz_authoring', __name__)


def _user() -> User:
    return User.find_by_sub(session['user']['sub'])


def _require_teacher():
    if session.get('user', {}).get('mode') != 'teacher':
        abort(403)


def _editable_deck(slug) -> tuple[Deck, User]:
    _require_teacher()
    user = _user()
    deck = Deck.query.filter_by(slug=slug).first_or_404()
    if not can_edit(deck, user, 'teacher'):
        abort(404)
    return deck, user


def _material(deck):
    if deck.lesson is not None:
        return deck.lesson
    if deck.module is not None:
        return generate.module_material(deck.module, brief=deck.description)
    return None


def _target(material, selected):
    """Resolve only objectives taught in this lesson or module."""
    if selected in (None, ""):
        return None
    if material is not None:
        for obj in material.objectives:
            if str(obj.id) == str(selected):
                return obj
    raise GenerationError("Choose an objective from this lesson or module.")


def _generate(lesson, count, user, avoid=(), objective=None):
    return generate.generate_questions(objective.lesson if objective else lesson, count, objective=objective,
                                       avoid=list(avoid), **generation_options(user))


def _count():
    return request.form.get('count', generate.DEFAULT_COUNT, type=int) or generate.DEFAULT_COUNT


# --- generating ---------------------------------------------------------------------------

@bp.post('/lessons/<int:lesson_id>/quizzes/generate')
def generate_for_lesson(lesson_id):
    _require_teacher()
    from models.lessons import Lesson
    lesson = db.session.get(Lesson, lesson_id) or abort(404)
    user = _user()
    try:
        objective = _target(lesson, request.form.get("objective_id"))
        questions = _generate(lesson, _count(), user, objective=objective)
    except GenerationError as e:
        flash(str(e), 'error')
        return redirect(url_for('view_lesson', lesson_id=lesson.id))

    deck = Deck(slug=f"lesson-{lesson.id}-{secrets.token_hex(3)}", name=f"{lesson.title}: quiz",
                description=f"Generated from the lesson “{lesson.title}”.", kind='questions',
                source='generated', status='draft', owner_id=user.id,
                lesson_id=lesson.id, module_id=lesson.module_id)
    db.session.add(deck)
    db.session.flush()
    added = generate.add_to_deck(deck, questions, objective_id=objective.id if objective else None)
    db.session.commit()
    flash(f"Generated {added} questions. Check them over, then publish.", 'success')
    return redirect(url_for('quiz_authoring.edit', slug=deck.slug))


@bp.post('/quizzes/<slug>/generate')
def generate_more(slug):
    deck, user = _editable_deck(slug)
    material = _material(deck)
    if material is None:
        flash("This quiz isn't attached to a lesson or module, so there's nothing to generate from.", 'error')
        return redirect(url_for('quiz_authoring.edit', slug=slug))
    try:
        objective = _target(material, request.form.get("objective_id"))
        questions = _generate(material, _count(), user, avoid=[c.front for c in deck.cards], objective=objective)
    except GenerationError as e:
        flash(str(e), 'error')
        return redirect(url_for('quiz_authoring.edit', slug=slug))
    added = generate.add_to_deck(deck, questions, objective_id=objective.id if objective else None)
    db.session.commit()
    flash(f"Added {added} questions." if added else "No new questions this time (all duplicates).",
          'success' if added else 'warning')
    return redirect(url_for('quiz_authoring.edit', slug=slug) + '#bottom')


# --- the editor ---------------------------------------------------------------------------

@bp.get('/quizzes/<slug>/edit')
def edit(slug):
    deck, _ = _editable_deck(slug)
    answered = dict(db.session.query(QuizAnswer.card_id, func.count())
                    .filter(QuizAnswer.card_id.in_([c.id for c in deck.cards] or [-1]))
                    .group_by(QuizAnswer.card_id).all())
    material = _material(deck)
    return render_template('quiz/edit.html', active_page='quizzes', deck=deck, cards=deck.active_cards(),
                           objectives=material.objectives if material else [],
                           answered=answered, letters=LETTERS, min_count=generate.MIN_COUNT,
                           max_count=generate.MAX_COUNT, default_count=generate.DEFAULT_COUNT)


@bp.post('/quizzes/<slug>/edit')
def update_deck(slug):
    deck, _ = _editable_deck(slug)
    try:
        update_details(deck, name=request.form.get('name', ''), description=request.form.get('description', ''),
                       subject_code=request.form.get('subject_code'))
    except ValueError as exc:
        flash(str(exc), 'error')
    else:
        db.session.commit()
        flash("Saved.", 'success')
    return redirect(url_for('quiz_authoring.edit', slug=slug))


def _own_card(deck, card_id) -> DeckCard:
    card = db.session.get(DeckCard, card_id)
    if card is None or card.deck_id != deck.id or card.retired_at is not None:
        abort(404)
    return card


@bp.post('/quizzes/<slug>/cards/<int:card_id>/suggest')
def suggest_card(slug, card_id):
    deck, user = _editable_deck(slug)
    _own_card(deck, card_id)
    material = _material(deck)
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or material is None or deck.kind != "questions":
        return jsonify(error="Select a question with lesson or module material."), 400
    try:
        objective = _target(material, body.get("objective_id"))
        result = revise_question(
            objective.lesson if objective else material, body.get("action"), body.get("values"),
            body.get("instructions", ""), objective=objective, avoid=[c.front for c in deck.cards],
            **generation_options(user))
    except GenerationError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(suggestions=result)


@bp.post('/quizzes/<slug>/cards/<int:card_id>')
def update_card(slug, card_id):
    deck, _ = _editable_deck(slug)
    card = _own_card(deck, card_id)
    anchor = url_for('quiz_authoring.edit', slug=slug) + f'#card-{card.id}'
    form = request.form
    try:
        objective_id = card.objective_id
        if "objective_id" in form:
            target = _target(_material(deck), form.get("objective_id"))
            objective_id = target.id if target else None
        edit = edited_question(
            form.get('question', ''), {k: form.get(f'choice_{k}', '') for k in LETTERS},
            form.getlist('correct'), form.get('explanation', ''),
        )
    except (ValueError, GenerationError) as exc:
        flash(str(exc), 'error')
        return redirect(anchor)
    key = front_key(edit.question)
    clash = DeckCard.query.filter(DeckCard.deck_id == deck.id, DeckCard.front_key == key,
                                  DeckCard.id != card.id).first()
    if clash:
        flash("Another question in this quiz already has that text.", 'error')
        return redirect(anchor)

    if (form.get("replace_card") == "1" and key != card.front_key
            and QuizAnswer.query.filter_by(card_id=card.id).first()):
        # A different question must not inherit the original card's review history.
        card.retired_at = datetime.utcnow()
        card = DeckCard(deck_id=deck.id, position=card.position, back="")
        db.session.add(card)
    card.objective_id = objective_id
    card.front, card.front_key = edit.question, key
    card.choices, card.correct, card.explanation = edit.choices, edit.correct, edit.explanation
    db.session.commit()
    flash("Question saved.", 'success')
    return redirect(url_for('quiz_authoring.edit', slug=slug) + f'#card-{card.id}')


@bp.post('/quizzes/<slug>/cards/<int:card_id>/remove')
def remove_card(slug, card_id):
    deck, _ = _editable_deck(slug)
    card = _own_card(deck, card_id)
    if QuizAnswer.query.filter_by(card_id=card.id).first():
        card.retired_at = datetime.utcnow()  # keep answer history
    else:
        db.session.delete(card)
    db.session.commit()
    flash("Question removed.", 'success')
    return redirect(url_for('quiz_authoring.edit', slug=slug))


@bp.post('/quizzes/<slug>/publish')
def publish(slug):
    deck, _ = _editable_deck(slug)
    try:
        if publish_draft(deck):
            db.session.commit()
            flash("Published: everyone can take this quiz now.", 'success')
    except ValueError as exc:
        flash(str(exc), 'error')
    return redirect(url_for('quiz_authoring.edit', slug=slug))


@bp.post('/quizzes/<slug>/delete')
def delete(slug):
    deck, _ = _editable_deck(slug)
    if not deck.is_draft:
        abort(400)  # published decks carry students' history
    lesson_id = deck.lesson_id
    db.session.delete(deck)
    db.session.commit()
    flash("Draft deleted.", 'success')
    return redirect(url_for('view_lesson', lesson_id=lesson_id) if lesson_id else url_for('quiz.index'))
