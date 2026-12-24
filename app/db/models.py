"""表结构定义。列的类型和默认值与现有 english_buddy.db 的表保持一致。"""

from sqlalchemy import Boolean, Column, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Word(Base):
    """词库：全局字典数据。"""

    __tablename__ = "words"

    id = Column(Integer, primary_key=True)
    head = Column(String, unique=True)
    phonetic = Column(String)
    meaning = Column(String)
    pos = Column(String)
    frq = Column(Integer)
    exchange = Column(String)
    exams = Column(String)
    source = Column(String)
    source_version = Column(String)


class User(Base):
    """学习者画像。"""

    __tablename__ = "user"

    id = Column(Integer, primary_key=True)
    name = Column(String)
    exam = Column(String)
    industry = Column(String)
    interests = Column(String)
    daily_new = Column(Integer, server_default="10")


class UserWord(Base):
    """某个学习者对某个词的学习状态（FSRS）。"""

    __tablename__ = "user_word"

    user_id = Column(Integer, primary_key=True)
    word_id = Column(Integer, primary_key=True)
    state = Column(String, server_default="new")
    due = Column(String)
    stability = Column(Float, server_default="0")
    difficulty = Column(Float, server_default="0")
    reps = Column(Integer, server_default="0")
    lapses = Column(Integer, server_default="0")
    last_review = Column(String)
    first_learned = Column(String)


class Article(Base):
    """文章：全局字典数据。"""

    __tablename__ = "article"

    id = Column(Integer, primary_key=True)
    url = Column(String, unique=True)
    title = Column(String)
    source = Column(String)
    category = Column(String)
    published = Column(String)
    content = Column(String)
    wordcount = Column(Integer)
    fetched_at = Column(String)


class AnswerLog(Base):
    """答题记录：只能追加的事实记录。"""

    __tablename__ = "answer_log"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    kind = Column(String)
    ref_id = Column(Integer)
    correct = Column(Integer)
    payload = Column(String)
    created_at = Column(String)


class SavedExerciseSet(Base):
    """某个用户在某篇文章上保存的一套练习题；题目内容（含答案）以 JSON 文本保存。"""

    __tablename__ = "saved_exercise_set"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    article_id = Column(Integer)
    payload = Column(Text)
    created_at = Column(String)


class ArticleStatus(Base):
    """某个用户对某篇文章的收藏和略过状态。"""

    __tablename__ = "article_status"

    user_id = Column(Integer, primary_key=True)
    article_id = Column(Integer, primary_key=True)
    favorite = Column(Integer, server_default="0")
    skipped_at = Column(String)


class UserSetting(Base):
    """用户的附加设置：一个设置名对应一行。"""

    __tablename__ = "user_setting"

    user_id = Column(Integer, primary_key=True)
    name = Column(String, primary_key=True)
    value = Column(String)


class ModelAnswer(Base):
    """模型的答案缓存：全局字典数据，按请求类型和输入内容的指纹各存一行。"""

    __tablename__ = "model_answer"

    kind = Column(String, primary_key=True)        # word、explain、translate、summarize
    input_hash = Column(String, primary_key=True)  # 输入内容的 SHA-256 指纹，避免给长文本建索引
    input_text = Column(Text)
    model = Column(String)
    result = Column(Text)                          # JSON
    created_at = Column(String)                    # ISO 格式的时间


class Book(Base):
    """用户上传的一本 PDF 书：用户数据。文件保存在仓库的 data/books/ 下，这里只存相对路径。"""

    __tablename__ = "book"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    title = Column(String)
    file_path = Column(String)                     # 相对仓库根目录的路径
    status = Column(String)                         # parsing 正在解析、ready 可以阅读、failed 解析失败
    progress = Column(Integer, server_default="0")  # 已解析的百分比
    page_count = Column(Integer)                    # PDF 的总页数
    position_page = Column(Integer)                 # 上次读到的页码
    error = Column(String)                          # 解析失败的原因
    created_at = Column(String)                     # ISO 格式的时间
    layout = Column(String)                         # original 原文样式、bilingual 对照样式


class BookChapter(Base):
    """书的一个目录条目：从 PDF 的目录读出来；没有目录时整本书是一章。"""

    __tablename__ = "book_chapter"

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer)
    title = Column(String)
    level = Column(Integer)                         # 目录的层级，从 1 开始
    start_page = Column(Integer)                    # 这一章的起始页码，从 1 开始


class BookPage(Base):
    """书的一页：保存清洗后的文字，段落之间用空行分隔。没有文字的页不保存。

    blocks 是排版信息：每一段的类型和图的位置，用 JSON 文字保存；为空表示这本书还没有排版。
    """

    __tablename__ = "book_page"

    book_id = Column(Integer, primary_key=True)
    page_no = Column(Integer, primary_key=True)
    text = Column(Text)
    blocks = Column(Text)


class BookTranslation(Base):
    """一本书某一页某一段的中文译文：按书、按页、按段落保存，删除书时一并删除。"""

    __tablename__ = "book_translation"
    __table_args__ = (UniqueConstraint("book_id", "page_no", "para_no"),)

    id = Column(Integer, primary_key=True)
    book_id = Column(Integer)
    page_no = Column(Integer)                        # 页码，从 1 开始
    para_no = Column(Integer)                        # 这一页的第几段，从 0 开始，和页面文字按空行切分后的顺序一致
    zh = Column(Text)                               # 中文译文
    created_at = Column(String)                     # ISO 格式的时间


class BookHighlight(Base):
    """读书时的标注：用户数据。起止位置是这一页文字里的字符下标。

    收藏的句子（kind 为 excerpt）在书删除后仍然保留，所以另外存一份书名，并且不建外键。
    """

    __tablename__ = "book_highlight"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    book_id = Column(Integer)
    kind = Column(String)                           # highlight 高亮、excerpt 收藏的句子
    page_no = Column(Integer)
    start = Column(Integer)
    end = Column(Integer)                           # 终点不包含在内
    color = Column(String)                           # yellow、green、blue、red；收藏的句子没有颜色
    note = Column(Text)                              # 笔记
    text = Column(Text)                              # 选中的原文
    book_title = Column(String)                      # 书名，书删除后仍能显示这句话来自哪本书
    created_at = Column(String)                     # ISO 格式的时间


class BookWord(Base):
    """在某本书里加入背词的词：用户数据。主键是书号加词号，同一本书里同一个词只有一行。"""

    __tablename__ = "book_word"

    book_id = Column(Integer, primary_key=True)
    word_id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    sentence = Column(Text)                          # 书里含有这个词的原句
    created_at = Column(String)                       # ISO 格式的时间


class Collection(Base):
    """收藏夹：用户数据。每个使用者有且只有一个默认收藏夹。"""

    __tablename__ = "collection"
    __table_args__ = (UniqueConstraint("user_id", "name"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    name = Column(String)                             # 名称，最多 40 个字符
    is_default = Column(Boolean, server_default="0")  # 是否为「默认收藏夹」
    created_at = Column(String)                       # ISO 格式的时间


class CollectionItem(Base):
    """收藏夹里的一条内容：用户数据。kind 是 word 单词、phrase 词组、sentence 句子或段落。

    book_id 不设外键：书删除后收藏的内容仍然保留。mark_id 是书里对应的虚线标注（book_highlight）的编号。
    """

    __tablename__ = "collection_item"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    collection_id = Column(Integer, ForeignKey("collection.id", ondelete="CASCADE"))
    kind = Column(String)
    text = Column(Text)                               # 收藏的文字，最多 1000 个字符
    meaning = Column(Text)                             # 释义或翻译，可空
    sentence = Column(Text)                            # 原句，最多 400 个字符
    book_id = Column(Integer)
    book_title = Column(String)
    page_no = Column(Integer)
    start = Column(Integer)                            # 在这一页文字里的起止位置
    end = Column(Integer)                              # 终点不包含在内
    mark_id = Column(Integer)
    created_at = Column(String)                        # ISO 格式的时间


class WordRelation(Base):
    """词库里的词在构词上的归属：派生（基词、词缀）、前缀、后缀、词源词根。全局字典数据，由命令行导入。
    同前缀、同词源词根的连线不单独存，查询时按 kind 加 name 分组得到。"""

    __tablename__ = "word_relation"
    __table_args__ = (
        Index("ix_word_relation_word", "word_id", "kind"),
        Index("ix_word_relation_name", "kind", "name"),
    )

    id = Column(Integer, primary_key=True)
    word_id = Column(Integer)                           # 词号
    kind = Column(String)                               # derive 派生、prefix 前缀、suffix 后缀、root 词源词根
    name = Column(String)                               # 词缀或词根的写法，例如 or、inter-、*per- (fare)
    base_word_id = Column(Integer)                      # 仅派生关系使用：基词的词号。基词不在词库里时为空


def to_dict(obj):
    """把一行数据转换成普通字典，用于接口返回。"""
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
