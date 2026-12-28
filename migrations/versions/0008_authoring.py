"""Module metadata and files attached to lessons and modules."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = depends_on = None


def upgrade():
    op.add_column("module", sa.Column("difficulty", sa.String(20), server_default="beginner"))
    op.add_column("module", sa.Column("tags", sa.JSON, server_default="[]"))
    op.create_table(
        "authoring_file",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("lesson_id", sa.Integer, sa.ForeignKey("lesson.id", ondelete="CASCADE")),
        sa.Column("module_id", sa.Integer, sa.ForeignKey("module.id", ondelete="CASCADE")),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("image_type", sa.String(32)),
        sa.Column("data", sa.LargeBinary, nullable=False),
    )


def downgrade():
    op.drop_table("authoring_file")
    op.drop_column("module", "tags")
    op.drop_column("module", "difficulty")
