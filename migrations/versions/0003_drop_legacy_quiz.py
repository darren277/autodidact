"""drop the legacy placeholder `quiz` table (replaced by quiz decks in 0002)

The old table held one free-text `content` blob per lesson and nothing in the app ever wrote
to it. Upgrading refuses to run if it does hold rows, so nothing is lost silently: move or
delete them first (docs/QUIZZES.md).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12 15:10:00

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table('quiz'):
        return
    rows = bind.execute(sa.text('SELECT count(*) FROM quiz')).scalar()
    if rows:
        raise RuntimeError(
            f"The legacy `quiz` table still has {rows} row(s). Migration 0003 drops it. "
            "Export or delete those rows (e.g. DELETE FROM quiz;) and run upgrade_db again."
        )
    op.drop_table('quiz')


def downgrade():
    op.create_table('quiz',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('content', sa.Text(), nullable=True),
    sa.Column('lesson_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['lesson_id'], ['lesson.id'], name=op.f('quiz_lesson_id_fkey')),
    sa.PrimaryKeyConstraint('id', name=op.f('quiz_pkey'))
    )
