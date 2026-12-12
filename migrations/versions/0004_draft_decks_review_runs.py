"""draft decks, review runs, card schedule

* deck.status: 'draft' (only its owner sees it: generated quizzes under review) or 'published'.
* quiz_attempt.kind: 'deck' or 'review' (cards due across decks; deck_id is NULL).
* card_review: each user's spaced-repetition schedule per card (lib/quiz/schedule.py).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12 11:13:39.460321

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('card_review',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('card_id', sa.Integer(), nullable=False),
    sa.Column('due_at', sa.DateTime(), nullable=False),
    sa.Column('interval_days', sa.Float(), nullable=False),
    sa.Column('ease', sa.Float(), nullable=False),
    sa.Column('reps', sa.Integer(), nullable=False),
    sa.Column('lapses', sa.Integer(), nullable=False),
    sa.Column('last_reviewed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['card_id'], ['deck_card.id'], name=op.f('card_review_card_id_fkey'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], name=op.f('card_review_user_id_fkey'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('card_review_pkey')),
    sa.UniqueConstraint('user_id', 'card_id', name=op.f('card_review_user_id_card_id_key'))
    )
    with op.batch_alter_table('card_review', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_card_review_card_id'), ['card_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_card_review_due_at'), ['due_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_card_review_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('deck', schema=None) as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(length=20), server_default='published', nullable=False))

    with op.batch_alter_table('quiz_attempt', schema=None) as batch_op:
        batch_op.add_column(sa.Column('kind', sa.String(length=20), server_default='deck', nullable=False))
        batch_op.alter_column('deck_id',
               existing_type=sa.INTEGER(),
               nullable=True)



def downgrade():
    # Review runs have no deck and can't survive deck_id becoming NOT NULL again.
    op.execute("DELETE FROM quiz_attempt WHERE deck_id IS NULL")
    with op.batch_alter_table('quiz_attempt', schema=None) as batch_op:
        batch_op.alter_column('deck_id',
               existing_type=sa.INTEGER(),
               nullable=False)
        batch_op.drop_column('kind')

    with op.batch_alter_table('deck', schema=None) as batch_op:
        batch_op.drop_column('status')

    with op.batch_alter_table('card_review', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_card_review_user_id'))
        batch_op.drop_index(batch_op.f('ix_card_review_due_at'))
        batch_op.drop_index(batch_op.f('ix_card_review_card_id'))

    op.drop_table('card_review')
