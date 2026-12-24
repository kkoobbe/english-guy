"""全部数据库查询和写入。

约定：
- 读取：函数自己打开并关闭会话，返回脱离会话的数据对象。
- 写入：一次写入对应一个事务；函数内部不调用任何外部服务。
"""

from datetime import date, datetime

import json

from sqlalchemy import and_, delete, func, insert, or_, select, tuple_, update

from .models import (
    AnswerLog, Article, ArticleStatus, Book, BookChapter, BookHighlight, BookPage, BookTranslation, BookWord,
    Collection, CollectionItem, ModelAnswer, SavedExerciseSet, User, UserSetting, UserWord, Word, WordRelation,
    to_dict,
)
from .session import Session

# 与 english_buddy.EXAMS 保持同一顺序
EXAM_IDS = ("cet4", "cet6", "kaoyan", "ielts", "toefl")


# ---------- 全局字典：词 ----------
def count_words() -> int:
    with Session() as s:
        return s.scalar(select(func.count()).select_from(Word))


def word_forms() -> list:
    """返回 (head, exchange) 列表，供词形还原建表。"""
    with Session() as s:
        return [tuple(r) for r in s.execute(select(Word.head, Word.exchange))]


def existing_heads() -> set:
    with Session() as s:
        return set(s.scalars(select(Word.head)))


def words_by_heads(heads) -> dict:
    """按小写词头批量查词，返回 {小写词头: Word}。"""
    if not heads:
        return {}
    with Session() as s:
        rows = s.scalars(select(Word).where(func.lower(Word.head).in_(list(heads))))
        return {w.head.lower(): w for w in rows}


def word_by_head(head):
    with Session() as s:
        return s.scalar(select(Word).where(func.lower(Word.head) == head))


def cloze_distractors(pos, word_id, head, frq, limit=12) -> list:
    """同词性、词频接近的其他词头，用作干扰项。"""
    with Session() as s:
        stmt = (
            select(Word.head)
            .where(Word.pos == pos, Word.id != word_id, Word.head != head)
            .order_by(func.abs(Word.frq - frq))
            .limit(limit)
        )
        return list(s.scalars(stmt))


def meanings_like(pos, word_id, limit=3) -> list:
    """同词性的其他释义，用作词义匹配的干扰项。"""
    with Session() as s:
        stmt = (
            select(Word.meaning)
            .where(Word.pos == pos, Word.id != word_id, Word.meaning != "")
            .order_by(func.random())
            .limit(limit)
        )
        return list(s.scalars(stmt))


def meanings_other_than(word_id, limit=3) -> list:
    """任意其他释义，词性相同的干扰项不够时使用。"""
    with Session() as s:
        stmt = (
            select(Word.meaning)
            .where(Word.id != word_id, Word.meaning != "")
            .order_by(func.random())
            .limit(limit)
        )
        return list(s.scalars(stmt))


def count_by_exam(exams) -> dict:
    """各考试的词数，返回 {考试: 数量}。"""
    out = {}
    with Session() as s:
        for exam in exams:
            stmt = select(func.count()).select_from(Word).where(Word.exams.contains(exam))
            out[exam] = s.scalar(stmt)
    return out


def heads_tagged(levels) -> set:
    """带有指定考试标签之一的全部词头（小写）。"""
    if not levels:
        return set()
    cond = or_(*[Word.exams.contains(level) for level in levels])
    with Session() as s:
        return set(s.scalars(select(func.lower(Word.head)).where(cond)))


def add_words(rows) -> int:
    """批量写入词。rows 是字段字典的列表；调用方负责先排除已存在的词头。"""
    if not rows:
        return 0
    with Session() as s, s.begin():
        s.execute(insert(Word), list(rows))
    return len(rows)


def join_exams(*groups) -> str:
    """把多组考试标签合成稳定顺序的空格分隔字符串。"""
    found = set()
    for group in groups:
        if not group:
            continue
        found.update(group.split() if isinstance(group, str) else group)
    return " ".join(exam for exam in EXAM_IDS if exam in found)


def import_exam_words(rows) -> dict:
    """插入新词，或合并已有词的字典字段和考试标签。不改动学习记录。"""
    inserted = updated = 0
    with Session() as s, s.begin():
        for start in range(0, len(rows), 400):
            chunk = rows[start:start + 400]
            found = {
                word.head: word
                for word in s.scalars(select(Word).where(Word.head.in_([row["head"] for row in chunk])))
            }
            new_rows = []
            for row in chunk:
                current = found.get(row["head"])
                if current is None:
                    new_rows.append({
                        "head": row["head"],
                        "phonetic": row["phonetic"],
                        "meaning": row["meaning"],
                        "pos": row["pos"],
                        "frq": None,
                        "exchange": row["exchange"],
                        "exams": join_exams(row["exams"]),
                        "source": row["source"],
                        "source_version": row["source_version"],
                    })
                    inserted += 1
                    continue
                for field in ("phonetic", "meaning", "pos", "exchange"):
                    if row[field]:
                        setattr(current, field, row[field])
                current.exams = join_exams(current.exams, row["exams"])
                current.source = row["source"]
                current.source_version = row["source_version"]
                updated += 1
            if new_rows:
                s.execute(insert(Word), new_rows)
    return {"inserted": inserted, "updated": updated}


def exam_book_stats(user_id, exams) -> list:
    """每个考试的词数，以及其中已有学习记录的词数。"""
    out = []
    with Session() as s:
        for exam in exams:
            cond = Word.exams.contains(exam)
            total = s.scalar(select(func.count()).select_from(Word).where(cond)) or 0
            learned = s.scalar(
                select(func.count())
                .select_from(Word)
                .join(UserWord, and_(UserWord.word_id == Word.id, UserWord.user_id == user_id))
                .where(cond)
            ) or 0
            out.append({"exam": exam, "total": total, "learned": learned})
    return out


def words_in_exam(exam, offset, limit) -> dict:
    """按词头升序分页返回一个考试里的词。"""
    offset = max(0, int(offset))
    limit = min(100, max(1, int(limit)))
    cond = Word.exams.contains(exam)
    with Session() as s:
        total = s.scalar(select(func.count()).select_from(Word).where(cond)) or 0
        rows = s.scalars(
            select(Word).where(cond).order_by(Word.head).offset(offset).limit(limit)
        ).all()
        words = [{
            "id": word.id,
            "head": word.head,
            "phonetic": word.phonetic or "",
            "pos": word.pos or "",
            "meaning": word.meaning or "",
        } for word in rows]
    return {"total": total, "offset": offset, "limit": limit, "words": words}


# ---------- 全局字典：文章 ----------
def count_articles() -> int:
    with Session() as s:
        return s.scalar(select(func.count()).select_from(Article))


def recent_articles(limit=60) -> list:
    with Session() as s:
        return list(s.scalars(select(Article).order_by(Article.id.desc()).limit(limit)))


def article_by_id(article_id):
    with Session() as s:
        return s.get(Article, article_id)


def article_by_url(url):
    with Session() as s:
        return s.scalar(select(Article).where(Article.url == url))


def add_article(**fields) -> bool:
    """写入一篇不重复的文章；url 已存在时不写入并返回 False。"""
    with Session() as s, s.begin():
        if s.scalar(select(Article.id).where(Article.url == fields["url"])) is not None:
            return False
        s.add(Article(**fields))
        return True


# ---------- 用户 ----------
def get_user(user_id):
    with Session() as s:
        return s.get(User, user_id)


def update_profile(user_id, exam, industry, interests, daily_new) -> None:
    with Session() as s, s.begin():
        u = s.get(User, user_id)
        u.exam = exam
        u.industry = industry
        u.interests = interests
        u.daily_new = daily_new


def count_user_words(user_id) -> int:
    with Session() as s:
        stmt = select(func.count()).select_from(UserWord).where(UserWord.user_id == user_id)
        return s.scalar(stmt)


def count_due(user_id, today) -> int:
    with Session() as s:
        stmt = select(func.count()).select_from(UserWord).where(
            UserWord.user_id == user_id, UserWord.due <= today)
        return s.scalar(stmt)


def recent_learned(user_id, since) -> list:
    """近期学过的词，返回字典列表。"""
    stmt = (
        select(Word.head, Word.id, UserWord.first_learned, UserWord.last_review, UserWord.state)
        .join(UserWord, UserWord.word_id == Word.id)
        .where(
            UserWord.user_id == user_id,
            or_(UserWord.last_review >= since, UserWord.first_learned >= since),
        )
    )
    with Session() as s:
        return [dict(r) for r in s.execute(stmt).mappings()]


def known_heads(user_id) -> set:
    stmt = (
        select(Word.head)
        .join(UserWord, UserWord.word_id == Word.id)
        .where(UserWord.user_id == user_id)
    )
    with Session() as s:
        return {h.lower() for h in s.scalars(stmt)}


def due_cards(user_id, today, limit) -> list:
    """到期需要复习的词，附带学习状态。"""
    stmt = (
        select(UserWord, Word)
        .join(Word, Word.id == UserWord.word_id)
        .where(UserWord.user_id == user_id, UserWord.due <= today)
        .order_by(UserWord.due)
        .limit(limit)
    )
    with Session() as s:
        rows = s.execute(stmt).all()
    return [{**to_dict(w), **_card_state(uw)} for uw, w in rows]


def new_words(user_id, exam, need) -> list:
    """该用户还没学过、属于目标考试的新词，按词头字母序排列。"""
    stmt = (
        select(Word)
        .outerjoin(UserWord, and_(UserWord.word_id == Word.id, UserWord.user_id == user_id))
        .where(UserWord.word_id.is_(None), Word.exams.contains(exam))
        .order_by(Word.head)
        .limit(need)
    )
    with Session() as s:
        rows = s.scalars(stmt).all()
    return [{**to_dict(w), "state": "new"} for w in rows]


def _card_state(uw) -> dict:
    return {"state": uw.state, "due": uw.due, "stability": uw.stability,
            "difficulty": uw.difficulty, "reps": uw.reps, "lapses": uw.lapses}


def user_word(user_id, word_id):
    with Session() as s:
        uw = s.get(UserWord, (user_id, word_id))
        return to_dict(uw) if uw is not None else None


def save_review(user_id, word_id, result, due, now) -> None:
    """保存一次复习结果；第一次复习某个词时新建学习状态。"""
    with Session() as s, s.begin():
        uw = s.get(UserWord, (user_id, word_id))
        if uw is None:
            uw = UserWord(user_id=user_id, word_id=word_id, first_learned=now)
            s.add(uw)
        uw.state = result["state"]
        uw.due = due
        uw.stability = result["stability"]
        uw.difficulty = result["difficulty"]
        uw.reps = result["reps"]
        uw.lapses = result["lapses"]
        uw.last_review = now


# ---------- 种子数据 ----------
def seed_if_empty(seed_words, seed_articles) -> None:
    """词、用户、文章三类数据各自为空时才写入种子数据。"""
    with Session() as s, s.begin():
        if s.scalar(select(func.count()).select_from(Word)) == 0:
            cols = ("head", "phonetic", "meaning", "pos", "frq", "exchange", "exams")
            s.execute(insert(Word), [dict(zip(cols, row)) for row in seed_words])
        if s.scalar(select(func.count()).select_from(User)) == 0:
            s.add(User(id=1, name="learner", exam="cet6", industry="manufacturing",
                       interests="energy,automobile", daily_new=10))
        if s.scalar(select(func.count()).select_from(Article)) == 0:
            for a in seed_articles:
                text = a["text"].strip()
                s.add(Article(
                    url=a["url"], title=a["title"], source=a["source"], category=a["category"],
                    published=date.today().isoformat(), content=text,
                    wordcount=len(text.split()),
                    fetched_at=datetime.now().isoformat(timespec="seconds"),
                ))


# ---------- 保存的练习题 ----------
def save_exercise_set(user_id, article_id, payload, now) -> int:
    """保存一套练习题（payload 是字典，按 JSON 文本保存），返回这套题的编号。"""
    text = json.dumps(payload, ensure_ascii=False)
    with Session() as s, s.begin():
        row = SavedExerciseSet(user_id=user_id, article_id=article_id, payload=text, created_at=now)
        s.add(row)
        s.flush()
        return row.id


def latest_exercise_set(user_id, article_id):
    """用户在文章上保存的最后一套题；没有时返回 None。"""
    stmt = (
        select(SavedExerciseSet)
        .where(SavedExerciseSet.user_id == user_id, SavedExerciseSet.article_id == article_id)
        .order_by(SavedExerciseSet.id.desc())
        .limit(1)
    )
    with Session() as s:
        row = s.scalar(stmt)
    if row is None:
        return None
    return {"id": row.id, "payload": json.loads(row.payload)}


def exercise_set_by_id(set_id):
    """按编号取一套题，附带它属于哪个用户；没有时返回 None。"""
    with Session() as s:
        row = s.get(SavedExerciseSet, set_id)
    if row is None:
        return None
    return {"id": row.id, "user_id": row.user_id, "payload": json.loads(row.payload)}


def word_by_id(word_id):
    with Session() as s:
        row = s.get(Word, word_id)
        return to_dict(row) if row is not None else None


def add_answer_log(user_id, kind, ref_id, correct, payload, created_at) -> None:
    with Session() as s, s.begin():
        s.add(AnswerLog(user_id=user_id, kind=kind, ref_id=ref_id, correct=correct,
                        payload=json.dumps(payload, ensure_ascii=False), created_at=created_at))


def answered_choices(user_id, set_id) -> dict:
    """一套题里已经作答的题目，返回 {题目编号: 首次提交的选择}。"""
    stmt = select(AnswerLog.payload).where(
        AnswerLog.user_id == user_id, AnswerLog.kind == "exercise", AnswerLog.ref_id == set_id)
    with Session() as s:
        rows = list(s.scalars(stmt))
    out = {}
    for text in rows:
        try:
            p = json.loads(text)
            out.setdefault(p["eid"], p.get("choice"))
        except (ValueError, KeyError, TypeError):
            continue
    return out


# ---------- 学习记录 ----------
def set_due_today(user_id, word_id, today, now) -> None:
    """只把到期时间改成今天；没有学习记录时先建一条。其余字段不动。"""
    with Session() as s, s.begin():
        uw = s.get(UserWord, (user_id, word_id))
        if uw is None:
            uw = UserWord(user_id=user_id, word_id=word_id, state="review", first_learned=now)
            s.add(uw)
        uw.due = today


# ---------- 文章状态 ----------
def article_statuses(user_id) -> list:
    """用户的收藏和略过状态，返回字典列表。"""
    with Session() as s:
        rows = s.scalars(select(ArticleStatus).where(ArticleStatus.user_id == user_id))
        return [to_dict(r) for r in rows]


def set_article_favorite(user_id, article_id, favorite) -> None:
    with Session() as s, s.begin():
        row = s.get(ArticleStatus, (user_id, article_id))
        if row is None:
            row = ArticleStatus(user_id=user_id, article_id=article_id, skipped_at=None)
            s.add(row)
        row.favorite = 1 if favorite else 0


def skip_articles(user_id, article_ids, now) -> int:
    """把未收藏的文章标记为已略过，返回本次新标记的数量。"""
    count = 0
    with Session() as s, s.begin():
        for article_id in article_ids:
            row = s.get(ArticleStatus, (user_id, article_id))
            if row is None:
                row = ArticleStatus(user_id=user_id, article_id=article_id, favorite=0)
                s.add(row)
            if row.favorite:
                continue
            if row.skipped_at is None:
                count += 1
            row.skipped_at = now
    return count


def restore_articles(user_id) -> int:
    """取消全部略过标记，返回被取消的数量。"""
    stmt = update(ArticleStatus).where(
        ArticleStatus.user_id == user_id, ArticleStatus.skipped_at.is_not(None)
    ).values(skipped_at=None)
    with Session() as s, s.begin():
        return s.execute(stmt).rowcount


# ---------- 查词例句 ----------
def articles_with_text(text, limit=60) -> list:
    """正文里包含指定文字的最近若干篇文章。"""
    stmt = (
        select(Article)
        .where(Article.content.ilike("%" + text + "%"))
        .order_by(Article.id.desc())
        .limit(limit)
    )
    with Session() as s:
        return list(s.scalars(stmt))


# ---------- 用户附加设置 ----------
def get_setting(user_id, name, default=None):
    with Session() as s:
        row = s.get(UserSetting, (user_id, name))
        return row.value if row is not None else default


def set_setting(user_id, name, value) -> None:
    with Session() as s, s.begin():
        row = s.get(UserSetting, (user_id, name))
        if row is None:
            s.add(UserSetting(user_id=user_id, name=name, value=str(value)))
        else:
            row.value = str(value)


# ---------- 模型答案缓存 ----------
def get_model_answer(kind, input_hash):
    """按请求类型和输入指纹查询已缓存的答案，没有时返回 None。"""
    with Session() as s:
        row = s.get(ModelAnswer, (kind, input_hash))
        return to_dict(row) if row is not None else None


def add_model_answer(kind, input_hash, input_text, model, result, created_at) -> dict:
    """写入一条答案；同一个键已经有答案时直接返回已有的那条。"""
    with Session() as s, s.begin():
        row = s.get(ModelAnswer, (kind, input_hash))
        if row is None:
            row = ModelAnswer(kind=kind, input_hash=input_hash, input_text=input_text,
                               model=model, result=result, created_at=created_at)
            s.add(row)
            s.flush()
        return to_dict(row)


# ---------- 上传的书 ----------
def add_book(user_id, title, file_path, created_at, layout="original") -> int:
    """上传后先记一本书，状态是正在解析；返回书号。"""
    with Session() as s, s.begin():
        row = Book(user_id=user_id, title=title, file_path=file_path, status="parsing",
                   progress=0, created_at=created_at, layout=layout)
        s.add(row)
        s.flush()
        return row.id


def set_book_layout(book_id, layout) -> bool:
    """修改一本书的样式；书不存在时返回 False。"""
    with Session() as s, s.begin():
        result = s.execute(update(Book).where(Book.id == book_id).values(layout=layout))
        return result.rowcount > 0


def book_by_id(book_id):
    with Session() as s:
        row = s.get(Book, book_id)
        return to_dict(row) if row is not None else None


def existing_book_ids(book_ids) -> set:
    """返回这些书号里仍然存在的书，用来判断收藏的句子的原书是否已经删除。"""
    if not book_ids:
        return set()
    with Session() as s:
        return set(s.scalars(select(Book.id).where(Book.id.in_(list(book_ids)))))


def update_book_progress(book_id, progress) -> None:
    with Session() as s, s.begin():
        s.execute(update(Book).where(Book.id == book_id).values(progress=progress))


def fail_book_parse(book_id, error) -> None:
    with Session() as s, s.begin():
        s.execute(update(Book).where(Book.id == book_id).values(status="failed", error=error))


def finish_book_parse(book_id, chapters, pages, page_count) -> None:
    """解析完成：保存目录和每一页的文字，把状态改为可以阅读。同一本书重复解析时先清掉旧结果。"""
    with Session() as s, s.begin():
        for table in (BookChapter, BookPage):
            s.execute(delete(table).where(table.book_id == book_id))
        book = s.get(Book, book_id)
        book.status = "ready"
        book.progress = 100
        book.page_count = page_count
        for c in chapters:
            s.add(BookChapter(book_id=book_id, title=c["title"], level=c["level"], start_page=c["start_page"]))
        for p in pages:
            s.add(BookPage(book_id=book_id, page_no=p["page_no"], text=p["text"], blocks=p.get("blocks")))


def list_books(user_id) -> list:
    """书列表，新上传的排在前面；带上每本书收藏的句子数和生词数。"""
    with Session() as s:
        books = s.scalars(select(Book).where(Book.user_id == user_id).order_by(Book.id.desc())).all()
        if not books:
            return []
        ids = [b.id for b in books]
        excerpts = dict(s.execute(
            select(BookHighlight.book_id, func.count()).where(
                BookHighlight.user_id == user_id, BookHighlight.kind == "excerpt",
                BookHighlight.book_id.in_(ids)).group_by(BookHighlight.book_id)).all())
        words = dict(s.execute(
            select(BookWord.book_id, func.count()).where(
                BookWord.user_id == user_id, BookWord.book_id.in_(ids)).group_by(BookWord.book_id)).all())
        return [{**to_dict(b), "excerpt_count": excerpts.get(b.id, 0), "word_count": words.get(b.id, 0)}
                for b in books]


def save_book_position(user_id, book_id, page_no) -> bool:
    with Session() as s, s.begin():
        result = s.execute(update(Book).where(Book.id == book_id, Book.user_id == user_id)
                           .values(position_page=page_no))
        return result.rowcount > 0


def book_chapters(book_id) -> list:
    with Session() as s:
        rows = s.scalars(select(BookChapter).where(BookChapter.book_id == book_id)
                         .order_by(BookChapter.start_page, BookChapter.id)).all()
        return [to_dict(r) for r in rows]


def book_pages(book_id, start, end) -> list:
    """起始页码之间的每一页的文字，按页码排序。"""
    with Session() as s:
        rows = s.execute(select(BookPage.page_no, BookPage.text, BookPage.blocks)
                         .where(BookPage.book_id == book_id, BookPage.page_no >= start,
                                BookPage.page_no <= end).order_by(BookPage.page_no)).all()
        return [{"page_no": r[0], "text": r[1], "blocks": r[2]} for r in rows]


def book_page_texts(book_id) -> list:
    """这本书每一页的文字，[(页码, 文字), ...]，按页码排序。"""
    with Session() as s:
        return [(r[0], r[1]) for r in s.execute(select(BookPage.page_no, BookPage.text)
                                               .where(BookPage.book_id == book_id).order_by(BookPage.page_no))]


def save_book_blocks(book_id, items) -> None:
    """保存每一页的排版信息，items 是 [(页码, blocks), ...]；页面文字不变。"""
    with Session() as s, s.begin():
        for page_no, blocks in items:
            s.execute(update(BookPage).where(BookPage.book_id == book_id, BookPage.page_no == page_no)
                     .values(blocks=blocks))


def book_translations(book_id) -> dict:
    """这本书已有的译文，{(页码, 段序号): 中文}。"""
    with Session() as s:
        rows = s.execute(select(BookTranslation.page_no, BookTranslation.para_no, BookTranslation.zh)
                         .where(BookTranslation.book_id == book_id)).all()
        return {(r[0], r[1]): r[2] for r in rows}


def save_book_translations(book_id, items, created_at) -> None:
    """保存一批译文，items 是 [(页码, 段序号, 中文), ...]；同一段已有译文时覆盖。"""
    with Session() as s, s.begin():
        keys = [(page_no, para_no) for page_no, para_no, _ in items]
        s.execute(delete(BookTranslation).where(
            BookTranslation.book_id == book_id, tuple_(BookTranslation.page_no, BookTranslation.para_no).in_(keys)))
        for page_no, para_no, zh in items:
            s.add(BookTranslation(book_id=book_id, page_no=page_no, para_no=para_no, zh=zh, created_at=created_at))


def delete_book_translations(book_id, keys) -> None:
    """删除几段的译文，keys 是 [(页码, 段序号), ...]。"""
    with Session() as s, s.begin():
        s.execute(delete(BookTranslation).where(
            BookTranslation.book_id == book_id, tuple_(BookTranslation.page_no, BookTranslation.para_no).in_(keys)))


def book_page_text(book_id, page_no) -> str | None:
    """这一页清洗后的文字，用来检查标注的位置；这一页没有文字时返回 None。"""
    with Session() as s:
        return s.scalar(select(BookPage.text).where(BookPage.book_id == book_id, BookPage.page_no == page_no))


# ---------- 读书标注：高亮和收藏的句子 ----------
def add_book_mark(user_id, book_id, kind, page_no, start, end, color, note, text, book_title, created_at) -> dict:
    with Session() as s, s.begin():
        row = BookHighlight(user_id=user_id, book_id=book_id, kind=kind, page_no=page_no, start=start, end=end,
                            color=color, note=note, text=text, book_title=book_title, created_at=created_at)
        s.add(row)
        s.flush()
        return to_dict(row)


def update_book_mark(user_id, mark_id, color, note) -> bool:
    """修改颜色或笔记；传 None 的项保持不变。"""
    with Session() as s, s.begin():
        row = s.get(BookHighlight, mark_id)
        if row is None or row.user_id != user_id:
            return False
        if color is not None:
            row.color = color
        if note is not None:
            row.note = note
        return True


def delete_book_mark(user_id, mark_id) -> bool:
    """删除一条标注；它对应的收藏内容（虚线标注）在同一事务里一起删除。"""
    with Session() as s, s.begin():
        result = s.execute(delete(BookHighlight).where(BookHighlight.id == mark_id,
                                                        BookHighlight.user_id == user_id))
        s.execute(delete(CollectionItem).where(CollectionItem.mark_id == mark_id,
                                               CollectionItem.user_id == user_id))
        return result.rowcount > 0


def book_marks(user_id, book_id) -> list:
    with Session() as s:
        rows = s.scalars(select(BookHighlight).where(
            BookHighlight.user_id == user_id, BookHighlight.book_id == book_id).order_by(BookHighlight.id)).all()
        return [to_dict(r) for r in rows]


# ---------- 书里的生词 ----------
def add_study_word(user_id, book_id, head, fields, sentence, created_at, due) -> dict:
    """把一个词加入背词：词库里没有时先写入词库，然后写 user_word 和 book_word，三步在同一个事务里完成。

    fields 是词库里没有时写入词库用的数据（head 以外的几项）；词库里有这个词时忽略。
    返回 {"word_id": 词号, "already": 是否已经在背词队列里, "created": 是否新写入了词库}。
    """
    with Session() as s, s.begin():
        word = s.scalar(select(Word).where(func.lower(Word.head) == head.lower()))
        created = False
        if word is None:
            if fields is None:
                raise ValueError("dictionary entry needed")
            word = Word(head=head, phonetic=fields["phonetic"], pos=fields["pos"], meaning=fields["meaning"],
                         frq=None, exchange="", exams="", source="reader", source_version=created_at[:10])
            s.add(word)
            s.flush()
            created = True
        already = s.get(UserWord, (user_id, word.id)) is not None
        if not already:
            s.add(UserWord(user_id=user_id, word_id=word.id, state="new", due=due, first_learned=created_at))
        if book_id is not None and s.get(BookWord, (book_id, word.id)) is None:
            s.add(BookWord(book_id=book_id, word_id=word.id, user_id=user_id, sentence=sentence,
                           created_at=created_at))
        return {"word_id": word.id, "already": already, "created": created}


def book_words(user_id, book_id) -> list:
    """这本书的生词清单，带上词库里的释义和书里的原句。"""
    with Session() as s:
        rows = s.execute(select(BookWord.word_id, Word.head, Word.phonetic, Word.pos, Word.meaning, BookWord.sentence)
                         .join(Word, Word.id == BookWord.word_id)
                         .where(BookWord.user_id == user_id, BookWord.book_id == book_id)
                         .order_by(BookWord.word_id)).all()
        return [{"word_id": r[0], "head": r[1], "phonetic": r[2], "pos": r[3], "meaning": r[4], "sentence": r[5]}
                for r in rows]


def delete_book(user_id, book_id) -> str | None:
    """删除一本书：连同它的目录、页面、高亮和生词清单；收藏的句子保留。返回文件路径，书不存在时返回 None。"""
    with Session() as s, s.begin():
        book = s.get(Book, book_id)
        if book is None or book.user_id != user_id:
            return None
        s.execute(delete(BookWord).where(BookWord.book_id == book_id, BookWord.user_id == user_id))
        s.execute(delete(BookHighlight).where(BookHighlight.book_id == book_id,
                                               BookHighlight.user_id == user_id,
                                               BookHighlight.kind != "excerpt"))
        s.execute(delete(BookChapter).where(BookChapter.book_id == book_id))
        s.execute(delete(BookPage).where(BookPage.book_id == book_id))
        s.execute(delete(BookTranslation).where(BookTranslation.book_id == book_id))
        s.delete(book)
        return book.file_path


# ---------- 收藏夹 ----------
def get_or_create_default_collection(user_id, created_at) -> dict:
    """取使用者的默认收藏夹；还没有时创建一个。"""
    with Session() as s, s.begin():
        row = s.scalar(select(Collection).where(Collection.user_id == user_id, Collection.is_default.is_(True)))
        if row is None:
            row = Collection(user_id=user_id, name="默认收藏夹", is_default=True, created_at=created_at)
            s.add(row)
            s.flush()
        return to_dict(row)


def collections(user_id) -> list:
    """收藏夹列表：默认收藏夹排最前，其余按创建时间从新到旧；每条带内容数量。"""
    with Session() as s:
        rows = s.execute(
            select(Collection, func.count(CollectionItem.id))
            .outerjoin(CollectionItem, CollectionItem.collection_id == Collection.id)
            .where(Collection.user_id == user_id)
            .group_by(Collection.id)
            .order_by(Collection.is_default.desc(), Collection.id.desc())).all()
        return [{**to_dict(c), "item_count": n} for c, n in rows]


def collection_by_id(user_id, collection_id):
    with Session() as s:
        row = s.get(Collection, collection_id)
        return to_dict(row) if row is not None and row.user_id == user_id else None


def add_collection(user_id, name, created_at):
    """新建收藏夹；同名时返回 None（唯一约束 (user_id, name) 加先查后写）。"""
    with Session() as s, s.begin():
        exists = s.scalar(select(Collection.id).where(Collection.user_id == user_id, Collection.name == name))
        if exists is not None:
            return None
        row = Collection(user_id=user_id, name=name, is_default=False, created_at=created_at)
        s.add(row)
        s.flush()
        return to_dict(row)


def delete_collection(user_id, collection_id) -> str:
    """删除收藏夹和里面的全部内容，返回 deleted。

    内容对应的虚线标注一起删除，除非别的收藏夹里还有内容指向同一个标注。默认收藏夹返回 default，不存在返回 missing。
    """
    with Session() as s, s.begin():
        row = s.get(Collection, collection_id)
        if row is None or row.user_id != user_id:
            return "missing"
        if row.is_default:
            return "default"
        _delete_items_and_marks(s, select(CollectionItem.id).where(
            CollectionItem.collection_id == collection_id, CollectionItem.user_id == user_id))
        s.execute(delete(Collection).where(Collection.id == collection_id))
        return "deleted"


def _delete_items_and_marks(s, item_ids) -> None:
    """删除这些收藏内容，以及只被它们使用的虚线标注。"""
    mark_ids = set(s.scalars(select(CollectionItem.mark_id).where(
        CollectionItem.id.in_(item_ids), CollectionItem.mark_id.isnot(None))).all())
    s.execute(delete(CollectionItem).where(CollectionItem.id.in_(item_ids)))
    if mark_ids:
        still_used = set(s.scalars(select(CollectionItem.mark_id).where(CollectionItem.mark_id.in_(mark_ids))))
        gone = list(mark_ids - still_used)
        if gone:
            s.execute(delete(BookHighlight).where(BookHighlight.id.in_(gone), BookHighlight.kind == "excerpt"))


def collection_items(user_id, collection_id) -> list:
    """某个收藏夹的内容，新的在前。"""
    with Session() as s:
        rows = s.scalars(select(CollectionItem).where(
            CollectionItem.user_id == user_id, CollectionItem.collection_id == collection_id)
            .order_by(CollectionItem.id.desc())).all()
        return [to_dict(r) for r in rows]


def add_collection_item(user_id, collection_id, kind, text, meaning, sentence, book_id, book_title,
                        page_no, start, end, created_at, with_mark) -> dict:
    """写入一条收藏内容；with_mark 为真时同时写入书里的虚线标注（收藏句子时）。

    同一个收藏夹里文字和原句都相同的条目不重复保存，返回 {"already": True, "item": 已有的那条}。
    """
    with Session() as s, s.begin():
        dup = s.scalar(select(CollectionItem).where(
            CollectionItem.user_id == user_id, CollectionItem.collection_id == collection_id,
            CollectionItem.text == text, CollectionItem.sentence == sentence))
        if dup is not None:
            return {"already": True, "item": to_dict(dup)}
        mark_id = None
        if with_mark:
            # 同一句话之前收藏过（书里已经有虚线）时沿用那个标注，不在书里重复画一条
            mark = s.scalar(select(BookHighlight).where(
                BookHighlight.user_id == user_id, BookHighlight.book_id == book_id,
                BookHighlight.kind == "excerpt", BookHighlight.page_no == page_no,
                BookHighlight.start == start, BookHighlight.end == end))
            if mark is None:
                mark = BookHighlight(user_id=user_id, book_id=book_id, kind="excerpt", page_no=page_no,
                                     start=start, end=end, color=None, note="", text=text,
                                     book_title=book_title, created_at=created_at)
                s.add(mark)
                s.flush()
            mark_id = mark.id
        row = CollectionItem(user_id=user_id, collection_id=collection_id, kind=kind, text=text, meaning=meaning,
                             sentence=sentence, book_id=book_id, book_title=book_title, page_no=page_no,
                             start=start, end=end, mark_id=mark_id, created_at=created_at)
        s.add(row)
        s.flush()
        return {"already": False, "item": to_dict(row)}


def delete_collection_item(user_id, item_id) -> bool:
    """删除一条收藏内容和它对应的虚线标注。"""
    with Session() as s, s.begin():
        row = s.get(CollectionItem, item_id)
        if row is None or row.user_id != user_id:
            return False
        _delete_items_and_marks(s, select(CollectionItem.id).where(CollectionItem.id == item_id,
                                                                  CollectionItem.user_id == user_id))
        return True


# ---------- 学习图谱 ----------
def studied_words(user_id) -> list:
    """学过或正在学的词：user_word 里状态不是 new 的词，按词头排序。"""
    stmt = (select(Word).join(UserWord, UserWord.word_id == Word.id)
            .where(UserWord.user_id == user_id, UserWord.state != "new")
            .order_by(Word.head))
    with Session() as s:
        rows = s.scalars(stmt).all()
    return [{"word_id": w.id, "head": w.head, "phonetic": w.phonetic or "", "pos": w.pos or "",
             "meaning": w.meaning or ""} for w in rows]


def collected_sentences(user_id) -> list:
    """所有收藏夹里收藏的句子和段落。"""
    with Session() as s:
        rows = s.scalars(select(CollectionItem).where(
            CollectionItem.user_id == user_id, CollectionItem.kind == "sentence")
            .order_by(CollectionItem.id)).all()
        return [to_dict(r) for r in rows]


def noted_marks(user_id) -> list:
    """写了笔记的标注（高亮或收藏的句子）；笔记去掉首尾空白后不能为空。"""
    with Session() as s:
        rows = s.scalars(select(BookHighlight).where(
            BookHighlight.user_id == user_id, func.trim(BookHighlight.note) != "")
            .order_by(BookHighlight.id)).all()
        return [to_dict(r) for r in rows]


def word_position(word_id, exams) -> dict | None:
    """一个词在词库里的位置：所在的考试（按 exams 的顺序取第一个包含它的）和按词头排序时它前面有几个词。

    排序方式和 words_in_exam 一致。词不存在或不在任何考试里时返回 None。
    """
    with Session() as s:
        word = s.get(Word, word_id)
        if word is None:
            return None
        for exam in exams:
            cond = Word.exams.contains(exam)
            if not word.exams or exam not in word.exams:
                continue
            offset = s.scalar(select(func.count()).select_from(Word).where(cond, Word.head < word.head)) or 0
            return {"exam": exam, "offset": offset,
                    "word": {"id": word.id, "head": word.head, "phonetic": word.phonetic or "",
                             "pos": word.pos or "", "meaning": word.meaning or ""}}
    return None


# ---------- 知识图谱 ----------
def vocab_graph_words() -> list:
    """词库里的全部单词：编号、拼写、释义和考试标签，按词头排序。"""
    with Session() as s:
        rows = s.scalars(select(Word).order_by(Word.head)).all()
    return [{"id": w.id, "head": w.head, "meaning": w.meaning or "", "exams": w.exams or ""} for w in rows]


# ---------- 知识图谱：词根词缀关系 ----------
def replace_word_relations(rows) -> int:
    """清空 word_relation 后写入全部关系行（字段字典的列表）。返回写入的行数。"""
    with Session() as s, s.begin():
        s.execute(delete(WordRelation))
        if rows:
            s.execute(insert(WordRelation), list(rows))
    return len(rows)


def word_relations(word_id, user_id) -> dict:
    """一个词自己的关系行，以及和它相连的词库里其他词。

    连线的规则：派生是它的基词、由它派生的词、以及和它由同一个基词派生的词；
    同前缀、同词源词根是带有相同写法的其他词。返回 {"own": [...], "links": [...]}，
    own 是 {kind, name, base_word_id}，links 是 {word_id, head, kind, name, learned}。
    """
    rel = WordRelation
    learned = select(UserWord.word_id).where(UserWord.user_id == user_id, UserWord.state != "new")
    with Session() as s:
        own = [{"kind": r[0], "name": r[1], "base_word_id": r[2]} for r in s.execute(
            select(rel.kind, rel.name, rel.base_word_id).where(rel.word_id == word_id)).all()]
        bases = sorted({r["base_word_id"] for r in own if r["base_word_id"] is not None})
        by_kind = {}
        for r in own:
            if r["kind"] in ("prefix", "root"):
                by_kind.setdefault(r["kind"], set()).add(r["name"])
        pairs = []
        conds = []
        if bases:
            # 基词本身
            stmt = (select(Word.id, Word.head, rel.name).join(rel, rel.word_id == word_id)
                    .where(Word.id == rel.base_word_id))
            for wid, head, name in s.execute(stmt).all():
                pairs.append({"word_id": wid, "head": head, "kind": "derive", "name": name, "base_word_id": None})
            conds.append(rel.base_word_id.in_(bases))
        conds.append(rel.base_word_id == word_id)      # 由它派生的词
        if conds:
            stmt = (select(rel.word_id, Word.head, rel.name, rel.base_word_id)
                    .join(Word, Word.id == rel.word_id)
                    .where(rel.kind == "derive", rel.word_id != word_id, or_(*conds)))
            for wid, head, name, base in s.execute(stmt).all():
                pairs.append({"word_id": wid, "head": head, "kind": "derive", "name": name, "base_word_id": base})
        for kind, names in by_kind.items():
            stmt = (select(rel.word_id, Word.head, rel.name)
                    .join(Word, Word.id == rel.word_id)
                    .where(rel.kind == kind, rel.name.in_(names), rel.word_id != word_id))
            for wid, head, name in s.execute(stmt).all():
                pairs.append({"word_id": wid, "head": head, "kind": kind, "name": name, "base_word_id": None})
        known = set()
        if pairs:
            known = set(s.scalars(learned.where(UserWord.word_id.in_([p["word_id"] for p in pairs]))).all())
    links, seen = [], set()
    for p in sorted(pairs, key=lambda p: (p["head"], p["name"])):
        key = (p["kind"], p["word_id"])
        if key not in seen:
            seen.add(key)
            p["learned"] = p["word_id"] in known
            links.append(p)
    return {"own": own, "links": links}


def studied_word_ids(user_id) -> set:
    """学过或正在学的词号。"""
    with Session() as s:
        return set(s.scalars(select(UserWord.word_id).where(
            UserWord.user_id == user_id, UserWord.state != "new")).all())
