"""建立收藏夹的两张表 collection、collection_item（已存在时跳过），并把原来收藏的句子复制进默认收藏夹。"""

import sqlalchemy as sa
from alembic import op

revision = "d5e2f7a1c8b3"
down_revision = "c3f8d1b6e2a7"
branch_labels = None
depends_on = None

TABLES = [
    ("collection", [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
        sa.UniqueConstraint("user_id", "name"),
    ]),
    ("collection_item", [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("collection_id", sa.Integer(), sa.ForeignKey("collection.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("meaning", sa.Text(), nullable=True),
        sa.Column("sentence", sa.Text(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("book_title", sa.String(), nullable=True),
        sa.Column("page_no", sa.Integer(), nullable=True),
        sa.Column("start", sa.Integer(), nullable=True),
        sa.Column("end", sa.Integer(), nullable=True),
        sa.Column("mark_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=True),
    ]),
]


def upgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, columns in TABLES:
        if name not in existing:
            op.create_table(name, *columns)
    # 原来收藏的句子（book_highlight 里 kind 为 excerpt 的记录）复制进各自使用者的默认收藏夹
    collection = sa.table("collection",
                          sa.column("id", sa.Integer()), sa.column("user_id", sa.Integer()),
                          sa.column("name", sa.String()), sa.column("is_default", sa.Boolean()),
                          sa.column("created_at", sa.String()))
    item = sa.table("collection_item",
                    sa.column("id", sa.Integer()), sa.column("user_id", sa.Integer()),
                    sa.column("collection_id", sa.Integer()), sa.column("kind", sa.String()),
                    sa.column("text", sa.Text()), sa.column("meaning", sa.Text()), sa.column("sentence", sa.Text()),
                    sa.column("book_id", sa.Integer()), sa.column("book_title", sa.String()),
                    sa.column("page_no", sa.Integer()), sa.column("start", sa.Integer()), sa.column("end", sa.Integer()),
                    sa.column("mark_id", sa.Integer()), sa.column("created_at", sa.String()))
    highlight = sa.table("book_highlight",
                        sa.column("id", sa.Integer()), sa.column("user_id", sa.Integer()),
                        sa.column("kind", sa.String()), sa.column("book_id", sa.Integer()),
                        sa.column("book_title", sa.String()), sa.column("page_no", sa.Integer()),
                        sa.column("start", sa.Integer()), sa.column("end", sa.Integer()),
                        sa.column("text", sa.Text()), sa.column("created_at", sa.String()))
    rows = bind.execute(sa.select(
        highlight.c.user_id, highlight.c.book_id, highlight.c.book_title, highlight.c.page_no, highlight.c.start,
        highlight.c.end, highlight.c.text, highlight.c.created_at, highlight.c.id)
        .where(highlight.c.kind == "excerpt").order_by(highlight.c.id)).all()
    if not rows:
        return
    first = bind.execute(sa.select(collection.c.id, collection.c.user_id)
                         .where(collection.c.is_default.is_(True))).all()
    default_id = {uid: cid for cid, uid in first}
    for user_id, book_id, book_title, page_no, start, end, text, created_at, mark_id in rows:
        if user_id not in default_id:
            bind.execute(collection.insert().values(
                user_id=user_id, name="默认收藏夹", is_default=True, created_at=created_at))
            default_id[user_id] = bind.execute(sa.select(collection.c.id).where(
                collection.c.user_id == user_id, collection.c.is_default.is_(True))).scalar()
        bind.execute(item.insert().values(
            user_id=user_id, collection_id=default_id[user_id], kind="sentence", text=text, meaning=None,
            sentence="", book_id=book_id, book_title=book_title, page_no=page_no, start=start, end=end,
            mark_id=mark_id, created_at=created_at))


def downgrade():
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name, _ in reversed(TABLES):
        if name in existing:
            op.drop_table(name)
