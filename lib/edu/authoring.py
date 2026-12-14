"""Curriculum and objective edits on in-memory objects. The caller owns persistence."""
from lib.edu.graph import PrerequisiteCycleError, set_prerequisites
from lib.edu.taxonomy import normalize_blooms_level


def can_view(curriculum, user):
    return curriculum.published or curriculum.owner_id in (None, user.id)


def can_edit(curriculum, user, *, teacher):
    return teacher and curriculum.owner_id in (None, user.id)


def update_curriculum(curriculum, *, title, description, published):
    title = title.strip()
    if not title:
        raise ValueError("A curriculum needs a title.")
    curriculum.title = title[:200]
    curriculum.description = description.strip() or None
    curriculum.published = published


def ordered_courses(selections):
    """Order (course, position text) pairs by position, then title. Keep each course once."""
    def sort_key(pair):
        course, raw = pair
        try:
            position = int(raw)
        except (ValueError, TypeError):
            position = 10 ** 6
        return position, course.title.lower()

    unique = {}
    for course, position in selections:
        unique.setdefault(course.id, (course, position))
    return [course for course, _ in sorted(unique.values(), key=sort_key)]


def update_objective(obj, *, statement, blooms_level=None, code="", acceptance_criteria="",
                     estimated_minutes="", prerequisites=None):
    """An omitted prerequisite list preserves existing links. An empty list clears them."""
    statement = " ".join(statement.split())
    if not statement:
        raise ValueError("An objective needs a statement.")
    level = normalize_blooms_level(blooms_level)
    minutes = estimated_minutes.strip()
    if minutes and not minutes.isdecimal():
        raise ValueError("Minutes must be a whole number.")
    duration = int(minutes) if minutes else None
    if prerequisites is not None:
        try:
            set_prerequisites(obj, [p for p in prerequisites if p is not obj])
        except PrerequisiteCycleError as exc:
            raise ValueError("Those prerequisites would make a circle (something would end up requiring itself).") from exc

    obj.statement = statement
    obj.blooms_level = level
    obj.code = code.strip()[:50] or None
    obj.acceptance_criteria = acceptance_criteria.strip() or None
    obj.estimated_minutes = duration


def move_objective(obj, direction):
    """Renumber siblings after a one-place move. Return whether anything changed."""
    siblings = list(obj.lesson.objectives)
    i = siblings.index(obj)
    j = i + {"up": -1, "down": 1}.get(direction, 0)
    if i == j or not 0 <= j < len(siblings):
        return False
    siblings[i], siblings[j] = siblings[j], siblings[i]
    for position, sibling in enumerate(siblings, 1):
        sibling.order = position
    return True
