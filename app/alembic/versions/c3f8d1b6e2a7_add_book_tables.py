"""建立读书功能的五张表：book、book_chapter、book_page、book_highlight、book_word。表已经存在时跳过。"""

import sqlalchemy as sa
from alembic import op

revision = "c3f8d1b6e2a7"
down_revision = "b7e1c2a9d4f0"
branch_labels = None
depends_on = None

TABLES = [
    ("book", [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("file_path", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("progress", sa.Integer(), server_default="0", nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("position_page", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
    ]),
    ("book_chapter", [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("level", sa.Integer(), nullable=True),
        sa.Column("start_page", sa.Integer(), nullable=True),
    ]),
    ("book_page", [
        sa.Column("book_id", sa.Integer(), primary_key=True),
        sa.Column("page_no", sa.Integer(), primary_key=True),
        sa.Column("text", sa.Text(), nullable=True),
    ]),
    ("book_highlight", [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(), nullable=True),
        sa.Column("page_no", sa.Integer(), nullable=True),
        sa.Column("start", sa.Integer(), nullable=True),
        sa.Column("end", sa.Integer(), nullable=True),
        sa.Column("color", sa.String(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("book_title", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
    ]),
    ("book_word", [
        sa.Column("book_id", sa.Integer(), primary_key=True),
        sa.Column("word_id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("sentence", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
    ]),
]


def upgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, columns in TABLES:
        if name not in existing:
            op.create_table(name, *columns)


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, _ in reversed(TABLES):
        if name in existing:
            op.drop_table(name)
