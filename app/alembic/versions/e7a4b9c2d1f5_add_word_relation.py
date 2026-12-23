"""建立词根词缀关系表 word_relation（已存在时跳过）。"""

import sqlalchemy as sa
from alembic import op

revision = "e7a4b9c2d1f5"
down_revision = "d5e2f7a1c8b3"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if "word_relation" in set(sa.inspect(bind).get_table_names()):
        return
    op.create_table(
        "word_relation",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("word_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(), nullable=True),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("base_word_id", sa.Integer(), nullable=True),
    )
    op.create_index("ix_word_relation_word", "word_relation", ["word_id", "kind"])
    op.create_index("ix_word_relation_name", "word_relation", ["kind", "name"])


def downgrade():
    bind = op.get_bind()
    if "word_relation" in set(sa.inspect(bind).get_table_names()):
        op.drop_table("word_relation")
