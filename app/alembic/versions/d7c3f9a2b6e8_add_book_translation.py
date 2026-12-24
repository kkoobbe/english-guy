"""新增译文表 book_translation。表已经存在时跳过。"""

import sqlalchemy as sa
from alembic import op

revision = "d7c3f9a2b6e8"
down_revision = "c5b2e7f9a1d4"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "book_translation" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "book_translation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("page_no", sa.Integer(), nullable=False),
        sa.Column("para_no", sa.Integer(), nullable=False),
        sa.Column("zh", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("book_id", "page_no", "para_no", name="uq_book_translation_para"),
    )


def downgrade():
    op.drop_table("book_translation")
