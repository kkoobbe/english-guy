"""为 book_page 增加排版信息列 blocks。列已经存在时跳过。"""

import sqlalchemy as sa
from alembic import op

revision = "c5b2e7f9a1d4"
down_revision = "f4a8c1d6b3e9"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "book_page" not in inspector.get_table_names():
        return
    if "blocks" not in {column["name"] for column in inspector.get_columns("book_page")}:
        # 已有的书这一列是空的，读书页按原来的方式显示；执行 relayout 后才有内容
        op.add_column("book_page", sa.Column("blocks", sa.Text(), nullable=True))


def downgrade():
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("book_page")}
    if "blocks" in columns:
        op.drop_column("book_page", "blocks")
