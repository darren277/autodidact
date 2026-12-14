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

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from sqlalchemy import func

from database import db
from lib.quiz import generate
from lib.quiz.generate import LETTERS, GenerationError
from models.quiz import Deck, DeckCard, QuizAnswer, front_key
from models.user import User
from settings import ASSISTANT_REASONING_EFFORT, GPT_MODEL_ID

bp = Blueprint('quiz_authoring', __name__)

EDITABLE_SOURCES = ('generated', 'manual')


def _user() -> User:
    return User.find_by_sub(session['user']['sub'])


def _require_teacher():
    if session.get('user', {}).get('mode') != 'teacher':
        abort(403)


def can_edit(deck: Deck, user: User, mode: str | None) -> bool:
    """Teachers edit their own drafts and any published generated/manual deck."""
    if mode != 'teacher' or deck.source not in EDITABLE_SOURCES:
        return False
    return deck.owner_id == user.id or (deck.owner_id is None and deck.status == 'published')


def _editable_deck(slug) -> tuple[Deck, User]:
    _require_teacher()
    user = _user()
    deck = Deck.query.filter_by(slug=slug).first_or_404()
    if not can_edit(deck, user, 'teacher'):
        abort(404)
    return deck, user


def _api_key(user) -> str | None:
    from utils.api_key_manager import get_user_api_key
    return get_user_api_key(user.sub)


def _generate(lesson, count, user, avoid=()):
    key = _api_key(user)
    if not key:
        raise GenerationError("Add your OpenAI API key in Settings to generate questions.")
    return generate.generate_questions(lesson, count, api_key=key, model=GPT_MODEL_ID,
                                       reasoning_effort=ASSISTANT_REASONING_EFFORT, avoid=list(avoid))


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
        questions = _generate(lesson, _count(), user)
    except GenerationError as e:
        flash(str(e), 'error')
        return redirect(url_for('view_lesson', lesson_id=lesson.id))

    deck = Deck(slug=f"lesson-{lesson.id}-{secrets.token_hex(3)}", name=f"{lesson.title}: quiz",
                description=f"Generated from the lesson “{lesson.title}”.", kind='questions',
                source='generated', status='draft', owner_id=user.id,
                lesson_id=lesson.id, module_id=lesson.module_id)
    db.session.add(deck)
    db.session.flush()
    added = generate.add_to_deck(deck, questions)
    db.session.commit()
    flash(f"Generated {added} questions. Check them over, then publish.", 'success')
    return redirect(url_for('quiz_authoring.edit', slug=deck.slug))


@bp.post('/quizzes/<slug>/generate')
def generate_more(slug):
    deck, user = _editable_deck(slug)
    if deck.lesson is not None:
        material = deck.lesson
    elif deck.module is not None:  # a module-level quiz (e.g. an exam): draw on every lesson
        material = generate.module_material(deck.module, brief=deck.description)
    else:
        flash("This quiz isn't attached to a lesson or module, so there's nothing to generate from.", 'error')
        return redirect(url_for('quiz_authoring.edit', slug=slug))
    try:
        questions = _generate(material, _count(), user, avoid=[c.front for c in deck.active_cards()])
    except GenerationError as e:
        flash(str(e), 'error')
        return redirect(url_for('quiz_authoring.edit', slug=slug))
    added = generate.add_to_deck(deck, questions)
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
    return render_template('quiz/edit.html', active_page='quizzes', deck=deck, cards=deck.active_cards(),
                           answered=answered, letters=LETTERS, min_count=generate.MIN_COUNT,
                           max_count=generate.MAX_COUNT, default_count=generate.DEFAULT_COUNT)


@bp.post('/quizzes/<slug>/edit')
def update_deck(slug):
    deck, _ = _editable_deck(slug)
    name = ' '.join(request.form.get('name', '').split())
    if not name:
        flash("The quiz needs a name.", 'error')
    else:
        deck.name = name[:200]
        deck.description = request.form.get('description', '').strip()
        if 'subject_code' in request.form:
            deck.subject_code = request.form['subject_code'].strip()[:50] or None
        db.session.commit()
        flash("Saved.", 'success')
    return redirect(url_for('quiz_authoring.edit', slug=slug))


def _own_card(deck, card_id) -> DeckCard:
    card = db.session.get(DeckCard, card_id)
    if card is None or card.deck_id != deck.id or card.retired_at is not None:
        abort(404)
    return card


@bp.post('/quizzes/<slug>/cards/<int:card_id>')
def update_card(slug, card_id):
    deck, _ = _editable_deck(slug)
    card = _own_card(deck, card_id)
    question = ' '.join(request.form.get('question', '').split())
    choices = {k: ' '.join(request.form.get(f'choice_{k}', '').split()) for k in LETTERS}
    correct = sorted({c for c in request.form.getlist('correct') if c in LETTERS})
    explanation = ' '.join(request.form.get('explanation', '').split())

    anchor = url_for('quiz_authoring.edit', slug=slug) + f'#card-{card.id}'
    if not question or not all(choices.values()):
        flash("A question needs its text and all four options.", 'error')
        return redirect(anchor)
    if not correct:
        flash("Mark at least one option as correct.", 'error')
        return redirect(anchor)
    key = front_key(question)
    clash = DeckCard.query.filter(DeckCard.deck_id == deck.id, DeckCard.front_key == key,
                                  DeckCard.id != card.id).first()
    if clash:
        flash("Another question in this quiz already has that text.", 'error')
        return redirect(anchor)

    card.front, card.front_key = question, key
    card.choices, card.correct, card.explanation = choices, correct, explanation
    db.session.commit()
    flash("Question saved.", 'success')
    return redirect(anchor)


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
    if not deck.is_draft:
        return redirect(url_for('quiz_authoring.edit', slug=slug))
    if not deck.active_cards():
        flash("Add at least one question before publishing.", 'error')
        return redirect(url_for('quiz_authoring.edit', slug=slug))
    deck.status, deck.owner_id = 'published', None
    db.session.commit()
    flash("Published: everyone can take this quiz now.", 'success')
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
