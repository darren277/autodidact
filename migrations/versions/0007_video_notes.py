"""Timed video notes and assigned instructors."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = depends_on = None


def upgrade():
    for table in ("course", "lesson"):
        op.add_column(table, sa.Column("instructor_id", sa.Integer, sa.ForeignKey("user.id", ondelete="SET NULL")))
    op.create_table(
        "video_note",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("lesson_id", sa.Integer, sa.ForeignKey("lesson.id", ondelete="CASCADE"), nullable=False),
        sa.Column("video_key", sa.String(64), nullable=False),
        sa.Column("author_id", sa.Integer, sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("shared", sa.Boolean, nullable=False),
        sa.Column("start_ms", sa.Integer, nullable=False),
        sa.Column("end_ms", sa.Integer, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.CheckConstraint("start_ms >= 0 AND end_ms > start_ms", name="valid_interval"),
    )
    op.create_index("ix_video_note_lookup", "video_note", ["lesson_id", "video_key", "start_ms"])


def downgrade():
    op.drop_table("video_note")
    for table in ("lesson", "course"):
        op.drop_column(table, "instructor_id")
