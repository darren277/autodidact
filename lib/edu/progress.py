"""A learner's position in a set of courses: what's done, what's blocked, what to learn next.

A lesson is done when its UserProgress says so. A module is done when all of its lessons are
(an empty module doesn't hold anything up), and a course when it has lessons and all of them
are done (an empty course has nothing to finish, so it never counts as done). A lesson can be learned
next when it isn't done and nothing it depends on is still open:
- its own prerequisite lessons,
- its module's prerequisite modules,
- its course's prerequisite courses.
"""
from __future__ import annotations

from dataclasses import dataclass, field


def ordered_lessons(course):
    for module in sorted(course.modules, key=lambda m: (m.order or 0, m.id)):
        for lesson in sorted(module.lessons, key=lambda l: (l.order or 0, l.id)):
            yield lesson


@dataclass
class Progress:
    done_lessons: set = field(default_factory=set)
    done_modules: set = field(default_factory=set)
    done_courses: set = field(default_factory=set)
    learnable: list = field(default_factory=list)  # lessons, in course/module/lesson order
    blocked_by: dict = field(default_factory=dict)  # lesson id -> ["Lesson X", "Module Y", ...]

    def course_counts(self, course):
        lessons = list(ordered_lessons(course))
        return sum(1 for l in lessons if l.id in self.done_lessons), len(lessons)

    def course_state(self, course):
        if course.id in self.done_courses:
            return "done"
        if all(p.id in self.done_courses for p in course.prerequisites):
            return "open"
        return "locked"

    def lesson_state(self, lesson):
        if lesson.id in self.done_lessons:
            return "done"
        return "locked" if self.blocked_by.get(lesson.id) else "open"


def progress_for(user, courses) -> Progress:
    """`courses` in the order to suggest them in (e.g. a curriculum's). Prerequisite courses
    outside the list still count, done or not."""
    from models.lessons import UserProgress

    courses = list(courses)
    every = {c.id: c for c in courses}
    for c in courses:  # prerequisites outside the list matter too
        for p in c.prerequisites:
            every.setdefault(p.id, p)
    lesson_ids = [l.id for c in every.values() for l in ordered_lessons(c)]
    done = set()
    if user is not None and lesson_ids:
        done = {lid for (lid,) in UserProgress.query
                .with_entities(UserProgress.lesson_id)
                .filter(UserProgress.user_id == user.id, UserProgress.is_completed.is_(True),
                        UserProgress.lesson_id.in_(lesson_ids))}
    p = Progress(done_lessons=done)
    for c in every.values():
        for m in c.modules:
            if all(l.id in done for l in m.lessons):
                p.done_modules.add(m.id)
    for c in every.values():
        if any(m.lessons for m in c.modules) and all(m.id in p.done_modules for m in c.modules):
            p.done_courses.add(c.id)

    for c in courses:
        for lesson in ordered_lessons(c):
            if lesson.id in done:
                continue
            module = lesson.module
            blockers = [f"Lesson “{x.title}”" for x in lesson.prerequisites if x.id not in done]
            blockers += [f"Module “{x.title}”" for x in module.prerequisites if x.id not in p.done_modules]
            blockers += [f"Course “{x.title}”" for x in c.prerequisites if x.id not in p.done_courses]
            if blockers:
                p.blocked_by[lesson.id] = blockers
            else:
                p.learnable.append(lesson)
    return p
