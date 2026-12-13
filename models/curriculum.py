"""Curricula, learning objectives, prerequisite edges and external references.

* A **Course** doubles as a syllabus (its syllabus fields live on `models.lessons.Course`).
* A **Curriculum** is an ordered set of courses; prerequisites between its courses make it a graph.
* A **LearningObjective** belongs to a lesson and carries a Bloom's level (revised taxonomy).
* Prerequisite edges exist at four levels (course, module, lesson, objective), one table each,
  each row meaning "<dependent> requires <prerequisite>". `lib/edu/graph.py` keeps them acyclic.
* **ExternalRef** remembers where an imported row came from (e.g. an OpenProject work package),
  so re-importing updates it instead of creating a duplicate. Nothing here depends on any source.
"""
from datetime import datetime

from database import db
from lib.edu.taxonomy import BLOOMS_LEVELS


def _prerequisite_table(name, target):
    """`<name>(<target>_id, prerequisite_id)`: the first requires the second."""
    col = f'{target}_id'
    return db.Table(
        name,
        db.Column(col, db.Integer, db.ForeignKey(f'{target}.id', ondelete='CASCADE'), primary_key=True),
        db.Column('prerequisite_id', db.Integer, db.ForeignKey(f'{target}.id', ondelete='CASCADE'),
                  primary_key=True, index=True),
        db.CheckConstraint(f'{col} <> prerequisite_id', name='not_self'),
    )


course_prerequisite = _prerequisite_table('course_prerequisite', 'course')
module_prerequisite = _prerequisite_table('module_prerequisite', 'module')
lesson_prerequisite = _prerequisite_table('lesson_prerequisite', 'lesson')
objective_prerequisite = _prerequisite_table('objective_prerequisite', 'learning_objective')


def prerequisites_relationship(model, table, target):
    """Self-referential many-to-many: `x.prerequisites` and its backref `x.dependents`."""
    col = f'{target}_id'
    return db.relationship(
        model, secondary=table,
        primaryjoin=f'{model}.id == {table.name}.c.{col}',
        secondaryjoin=f'{model}.id == {table.name}.c.prerequisite_id',
        backref=db.backref('dependents', lazy='select'),
        lazy='select', order_by=f'{model}.id',
    )


class LearningObjective(db.Model):
    __tablename__ = 'learning_objective'

    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey('lesson.id', ondelete='CASCADE'), nullable=False, index=True)
    code = db.Column(db.String(50), nullable=True)            # e.g. "ANTH101-1.1-a"
    statement = db.Column(db.Text, nullable=False)           # "Explain why ..." (one observable outcome)
    blooms_level = db.Column(db.String(20), nullable=True)   # one of BLOOMS_LEVELS
    acceptance_criteria = db.Column(db.Text, nullable=True)  # how you know it's met (Markdown)
    estimated_minutes = db.Column(db.Integer, nullable=True)
    order = db.Column(db.Integer, nullable=False, default=1, server_default='1')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.CheckConstraint(
            'blooms_level IS NULL OR blooms_level IN (' + ', '.join(f"'{b}'" for b in BLOOMS_LEVELS) + ')',
            name='blooms_level'),
    )

    lesson = db.relationship('Lesson', back_populates='objectives')
    prerequisites = prerequisites_relationship('LearningObjective', objective_prerequisite, 'learning_objective')

    def __repr__(self):
        return f"LearningObjective({self.id}, {self.statement[:40]!r})"

    def json(self):
        return {
            'id': self.id,
            'lesson_id': self.lesson_id,
            'code': self.code,
            'statement': self.statement,
            'blooms_level': self.blooms_level,
            'acceptance_criteria': self.acceptance_criteria,
            'estimated_minutes': self.estimated_minutes,
            'order': self.order,
            'prerequisites': [p.id for p in self.prerequisites],
        }


class Curriculum(db.Model):
    __tablename__ = 'curriculum'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'), nullable=True, index=True)
    published = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    course_links = db.relationship('CurriculumCourse', back_populates='curriculum',
                                   order_by='CurriculumCourse.position', cascade='all, delete-orphan')

    @property
    def courses(self):
        return [link.course for link in self.course_links]

    def set_courses(self, courses):
        """Replace the membership with `courses`, in that order."""
        self.course_links = [CurriculumCourse(course=c, position=i) for i, c in enumerate(courses, 1)]

    def __repr__(self):
        return f"Curriculum({self.title!r})"

    def json(self):
        ids = {c.id for c in self.courses}
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'published': self.published,
            'courses': [c.id for c in self.courses],
            # prerequisite edges among this curriculum's own courses: [dependent, prerequisite]
            'edges': [[c.id, p.id] for c in self.courses for p in c.prerequisites if p.id in ids],
        }


class CurriculumCourse(db.Model):
    __tablename__ = 'curriculum_course'

    curriculum_id = db.Column(db.Integer, db.ForeignKey('curriculum.id', ondelete='CASCADE'), primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('course.id', ondelete='CASCADE'), primary_key=True, index=True)
    position = db.Column(db.Integer, nullable=False, default=1, server_default='1')

    curriculum = db.relationship('Curriculum', back_populates='course_links')
    course = db.relationship('Course', back_populates='curriculum_links')


class ExternalRef(db.Model):
    """One imported row's origin: (source, instance, external id) -> (entity type, local id)."""
    __tablename__ = 'external_ref'

    ENTITY_TYPES = ('curriculum', 'course', 'module', 'lesson', 'learning_objective', 'deck')

    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(50), nullable=False)          # 'openproject', 'bundle', ...
    source_instance = db.Column(db.String(200), nullable=False, default='', server_default='')  # base URL etc.
    external_id = db.Column(db.String(100), nullable=False)
    entity_type = db.Column(db.String(30), nullable=False)
    entity_id = db.Column(db.Integer, nullable=False)
    content_hash = db.Column(db.String(64), nullable=True)    # of the imported content, to spot local edits
    synced_at = db.Column(db.DateTime, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('source', 'source_instance', 'external_id'),
        db.Index('ix_external_ref_entity', 'entity_type', 'entity_id'),
    )

    @classmethod
    def lookup(cls, source, external_id, source_instance=''):
        return cls.query.filter_by(source=source, source_instance=source_instance,
                                   external_id=str(external_id)).one_or_none()

    @classmethod
    def for_entity(cls, entity_type, entity_id):
        return cls.query.filter_by(entity_type=entity_type, entity_id=entity_id).all()

    def __repr__(self):
        return f"ExternalRef({self.source}:{self.external_id} -> {self.entity_type}:{self.entity_id})"
