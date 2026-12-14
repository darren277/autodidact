"""subject codes on courses and decks

* course.subject_code, deck.subject_code: an optional code in any subject classification you use
  (Dewey, a personal decimal taxonomy, ...). A deck's code overrides its course's. Mastery per subject
  (lib/edu/mastery.py, GET /api/mastery) groups quiz cards by it.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-13 19:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('course', 'deck'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('subject_code', sa.String(length=50), nullable=True))
            batch_op.create_index(batch_op.f(f'ix_{table}_subject_code'), ['subject_code'], unique=False)


def downgrade():
    for table in ('deck', 'course'):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_index(batch_op.f(f'ix_{table}_subject_code'))
            batch_op.drop_column('subject_code')
