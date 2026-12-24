"""为 book 增加样式列 layout。列已经存在时跳过。"""

import sqlalchemy as sa
from alembic import op

revision = "f4a8c1d6b3e9"
down_revision = "e7a4b9c2d1f5"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "book" not in inspector.get_table_names():
        return
    if "layout" not in {column["name"] for column in inspector.get_columns("book")}:
        # 已有的书这一列是空的，读取时按原文样式处理
        op.add_column("book", sa.Column("layout", sa.String(), nullable=True))


def downgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("book")}
    if "layout" in columns:
        op.drop_column("book", "layout")
