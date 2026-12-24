"""HTTP 接口层（FastAPI）。

这里只做三件事：解析请求、调用 english_buddy.py 里的业务函数、把结果转成 JSON 返回。
算法在 english_buddy.py，数据库操作在 db/，本文件不写 SQL。

接口路径和出错格式沿用迁移前的 http.server 版本：出错时返回 {"error": ...}，
找不到为 404，其余为 500。
"""

import os
import threading
import urllib.parse
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

import db
import english_buddy as buddy
import llm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 仓库根目录
PROTOTYPE_DIR = os.path.join(ROOT, "prototype")


@asynccontextmanager
async def lifespan(app):
    """服务启动时建表、写入种子数据，并在文章不足时后台补抓（无网络也能用种子文章）。"""
    buddy.init_db()
    threading.Thread(target=buddy.ensure_articles, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan)


# ---------- 出错格式：统一为 {"error": ...} ----------
@app.exception_handler(StarletteHTTPException)
async def http_error(request, exc):
    if exc.status_code == 405 or exc.detail == "Not Found":
        return JSONResponse(status_code=404, content={"error": "no route"})
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    """请求不合法时沿用旧服务的行为：路径或请求体不合法按 404 / 500 返回。"""
    first = exc.errors()[0]
    if first.get("loc") and first["loc"][0] == "path":
        return JSONResponse(status_code=404, content={"error": "no route"})
    msg = f"'{first['loc'][-1]}'" if first.get("type") == "missing" else first.get("msg", "bad request")
    return JSONResponse(status_code=500, content={"error": msg})


@app.exception_handler(Exception)
async def unhandled_error(request, exc):
    return JSONResponse(status_code=500, content={"error": str(exc)})


# ---------- 请求体 ----------
class ReviewIn(BaseModel):
    word_id: int
    rating: int


class ProfileIn(BaseModel):
    exam: str | None = None            # 传了考试目标才保存考试、行业、兴趣、每日新词
    industry: str = "manufacturing"
    interests: str = ""
    daily_new: int = 10
    gen_ratio: int | None = None       # 文章来源比例：AI 生成文章所占百分比，不传则保持原值
    study_difficulty: str | None = None   # 背词难度：hard、medium、easy，不传则保持原值


class AnswerIn(BaseModel):
    set_id: int
    eid: str
    answer: int


class FavoriteIn(BaseModel):
    favorite: bool


class AIWordIn(BaseModel):
    word: str


class AITextIn(BaseModel):
    action: str
    text: str


# ---------- 词库 ----------
@app.get("/api/books")
def get_books():
    return buddy.exam_books()


@app.get("/api/books/{exam}/words")
def get_book_words(exam: str, offset: int = 0, limit: int = 40):
    page = buddy.exam_words(exam, offset, limit)
    if page is None:
        raise HTTPException(status_code=404, detail="not found")
    return page


# ---------- 学习 ----------
@app.get("/api/state")
def get_state():
    return buddy.get_state()


@app.get("/api/deck")
def get_deck():
    return buddy.get_deck()


@app.post("/api/review")
def post_review(body: ReviewIn):
    return buddy.post_review(1, body.word_id, body.rating)


@app.post("/api/profile")
def post_profile(body: ProfileIn):
    """只保存请求里传了的偏好；难度不合法时报错，并且不保存任何偏好。"""
    if body.study_difficulty is not None and body.study_difficulty not in buddy.STUDY_DIFFICULTIES:
        raise HTTPException(status_code=500, detail="invalid study_difficulty")
    if body.exam is not None:
        db.update_profile(1, body.exam, body.industry, body.interests, body.daily_new)
    if body.study_difficulty is not None:
        buddy.save_study_difficulty(body.study_difficulty)
    if body.gen_ratio is not None:
        buddy.save_gen_ratio(body.gen_ratio)
    return {"ok": True}


@app.get("/api/articles")
def get_articles():
    articles, target = buddy.recommend(1)
    return {"articles": articles, "target_count": len(target)}


@app.get("/api/article/{article_id}")
def get_article(article_id: int):
    article = buddy.get_article(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="not found")
    return article


@app.get("/api/article/{article_id}/exercises")
def get_exercises(article_id: int):
    data = buddy.get_exercise_set(1, article_id)
    if data is None:
        raise HTTPException(status_code=404, detail="not found")
    return data


@app.post("/api/article/{article_id}/exercises")
def post_exercises(article_id: int):
    """为这篇文章生成并保存新的一套题（「再来一组」）。"""
    data = buddy.get_exercise_set(1, article_id, new=True)
    if data is None:
        raise HTTPException(status_code=404, detail="not found")
    return data


@app.post("/api/exercise/answer")
def post_exercise_answer(body: AnswerIn):
    result = buddy.grade_exercise(1, body.set_id, body.eid, body.answer)
    if result is None:
        raise HTTPException(status_code=404, detail="not found")
    return result


@app.post("/api/word/{word_id}/due-today")
def post_due_today(word_id: int):
    if not buddy.request_due_today(word_id):
        raise HTTPException(status_code=404, detail="not found")
    return {"ok": True, "word_id": word_id}


# ---------- 查词 ----------
@app.get("/api/word/{form}")
def get_word(form: str):
    return buddy.lookup_word(form)


# ---------- 模型：解释词库里没有的词、处理选中的文字 ----------
@app.post("/api/ai/word")
def post_ai_word(body: AIWordIn):
    try:
        return buddy.explain_word(body.word)
    except llm.ModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError:
        raise HTTPException(status_code=500, detail="bad request")


@app.post("/api/ai/text")
def post_ai_text(body: AITextIn):
    try:
        return buddy.ask_text(body.action, body.text)
    except llm.ModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError:
        raise HTTPException(status_code=500, detail="bad request")


# ---------- 文章收藏、清空推荐、再次推荐 ----------
@app.post("/api/article/{article_id}/favorite")
def post_favorite(article_id: int, body: FavoriteIn):
    if not buddy.set_favorite(article_id, body.favorite):
        raise HTTPException(status_code=404, detail="not found")
    return {"ok": True}


@app.post("/api/articles/skip")
def post_skip():
    return {"ok": True, "skipped": buddy.skip_recommendations()}


@app.post("/api/articles/restore")
def post_restore():
    buddy.restore_recommendations()
    return {"ok": True}


@app.post("/api/fetch")
def post_fetch():
    return {"started": buddy.start_bg_fetch(), **buddy.FETCH}


@app.get("/api/fetch/status")
def get_fetch_status():
    return {**buddy.FETCH, "articles": db.count_articles()}


# ---------- 我的书：上传 PDF、读书、标注 ----------
class MarkIn(BaseModel):
    kind: str = "highlight"           # highlight 高亮、excerpt 收藏的句子
    page_no: int
    start: int                        # 这一页文字里的起点和终点（终点不包含在内）
    end: int
    color: str | None = None
    note: str = ""
    text: str


class MarkPatch(BaseModel):
    color: str | None = None          # 不传的项保持不变
    note: str | None = None


class PositionIn(BaseModel):
    page_no: int


class LayoutIn(BaseModel):
    layout: str                          # original 原文样式、bilingual 对照样式


class StudyWordIn(BaseModel):
    word: str
    book_id: int | None = None
    phonetic: str | None = None       # 词库里没有时，模型给出的音标、词性、释义
    pos: str | None = None
    meaning: str | None = None
    sentence: str = ""                # 书里含有这个词的原句


class CollectionIn(BaseModel):
    name: str


class CollectionItemIn(BaseModel):
    text: str
    book_id: int
    page_no: int
    start: int                          # 这一页文字里的起点和终点（终点不包含在内）
    end: int
    meaning: str | None = None          # 翻译卡片里已经翻译好的结果；传了就不再调用模型


@app.get("/api/mybooks")
def get_mybooks():
    return {"books": buddy.my_books()}


@app.post("/api/mybooks")
async def post_mybook(request: Request):
    """上传一本 PDF：请求体是文件内容，书名放在 X-Filename 请求头里（已做 URL 编码）；
    样式放在地址里（layout=original 或 bilingual），不传按原文样式。"""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > buddy.MAX_BOOK_BYTES:
        raise HTTPException(status_code=400, detail="文件超过 50 MB")
    filename = urllib.parse.unquote(request.headers.get("x-filename", ""))
    try:
        book = buddy.upload_book(filename, await request.body(), request.query_params.get("layout"))
    except buddy.BookError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError:
        raise HTTPException(status_code=400, detail="bad request")
    return book


# ---------- 收藏夹：收藏读书时选中的单词、词组、句子 ----------
@app.get("/api/collections")
def get_collections():
    """收藏夹列表；第一次调用时自动有「默认收藏夹」。"""
    return {"collections": buddy.collection_list()}


@app.post("/api/collections")
def post_collection(body: CollectionIn):
    """新建收藏夹；名称重复或不合法时返回 400。"""
    try:
        return buddy.create_collection(body.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/collections/{collection_id}")
def delete_collection(collection_id: int):
    """删除收藏夹和里面的全部内容。默认收藏夹返回 400；不存在返回 404。"""
    try:
        buddy.delete_collection(collection_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")
    except ValueError:
        raise HTTPException(status_code=400, detail="default collection")
    return {"ok": True}


@app.get("/api/collections/{collection_id}/items")
def get_collection_items(collection_id: int):
    """某个收藏夹的内容，新的在前；每条带 book_exists（原书是否还在）。"""
    try:
        return {"items": buddy.collection_items(collection_id)}
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")


@app.post("/api/collections/{collection_id}/items")
def post_collection_item(collection_id: int, body: CollectionItemIn):
    """收藏一条内容。kind、原句和释义由后端确定；模型不可用时不保存，返回 503。"""
    try:
        return buddy.save_collection_item(collection_id, body.model_dump())
    except llm.ModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="bad request")


@app.delete("/api/collections/items/{item_id}")
def delete_collection_item(item_id: int):
    """删除一条收藏内容和它在书里的虚线标注；不存在返回 404。"""
    try:
        buddy.delete_collection_item(item_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")
    return {"ok": True}


@app.get("/api/mybooks/{book_id}")
def get_mybook(book_id: int):
    book = buddy.get_my_book(book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="not found")
    return book


@app.get("/api/mybooks/{book_id}/pages")
def get_mybook_pages(book_id: int, frm: int = Query(1, alias="from"), to: int = 1):
    """起始页码之间的页面，每页带 trans：和段落顺序相同的译文数组，没有译文的段落是空值。"""
    pages = buddy.get_book_pages(book_id, frm, to)
    if pages is None:
        raise HTTPException(status_code=404, detail="not found")
    return {"pages": pages}


@app.post("/api/mybooks/{book_id}/translate")
def post_mybook_translate(book_id: int):
    """开始翻译（在后台进行）并返回进度；这本书正在翻译时只返回进度。书不存在 404，没有配置模型密钥 503，另一本书正在翻译 409。"""
    try:
        return buddy.start_translation(book_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")
    except buddy.BookError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except llm.ModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@app.post("/api/mybooks/{book_id}/translate/stop")
def post_mybook_translate_stop(book_id: int):
    """请求停止翻译：做完当前这一批后停下。书不存在 404。"""
    try:
        return buddy.stop_translation(book_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")


@app.get("/api/mybooks/{book_id}/translate")
def get_mybook_translate(book_id: int):
    """翻译进度 {status, done, total, error}；书不存在 404。"""
    try:
        return buddy.translation_status(book_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")


@app.get("/api/mybooks/{book_id}/figures/{name}")
def get_mybook_figure(book_id: int, name: str):
    """一张图（或表格）的截图，文件名是「页码-序号.png」；书或图片不存在返回 404。"""
    path = buddy.figure_path(book_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.delete("/api/mybooks/{book_id}")
def delete_mybook(book_id: int):
    if not buddy.delete_my_book(book_id):
        raise HTTPException(status_code=404, detail="not found")
    return {"ok": True}


@app.patch("/api/mybooks/{book_id}/layout")
def patch_mybook_layout(book_id: int, body: LayoutIn):
    """修改一本书的样式；取值不对返回 400，书不存在返回 404。"""
    try:
        book = buddy.set_book_layout(book_id, body.layout)
    except ValueError:
        raise HTTPException(status_code=400, detail="bad request")
    if book is None:
        raise HTTPException(status_code=404, detail="not found")
    return book


@app.post("/api/mybooks/{book_id}/marks")
def post_mybook_mark(book_id: int, body: MarkIn):
    try:
        return buddy.add_mark(book_id, body.kind, body.page_no, body.start, body.end, body.color, body.note, body.text)
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")
    except (ValueError, TypeError):
        raise HTTPException(status_code=500, detail="bad request")


@app.patch("/api/mybooks/{book_id}/marks/{mark_id}")
def patch_mybook_mark(book_id: int, mark_id: int, body: MarkPatch):
    try:
        if not buddy.update_mark(book_id, mark_id, body.color, body.note):
            raise HTTPException(status_code=404, detail="not found")
    except (ValueError, TypeError):
        raise HTTPException(status_code=500, detail="bad request")
    marks = {mark["id"]: mark for mark in buddy.get_my_book(book_id)["marks"]}
    return marks[mark_id]


@app.delete("/api/mybooks/{book_id}/marks/{mark_id}")
def delete_mybook_mark(book_id: int, mark_id: int):
    if not buddy.delete_mark(book_id, mark_id):
        raise HTTPException(status_code=404, detail="not found")
    return {"ok": True}


@app.put("/api/mybooks/{book_id}/position")
def put_mybook_position(book_id: int, body: PositionIn):
    try:
        if not buddy.save_position(book_id, body.page_no):
            raise HTTPException(status_code=404, detail="not found")
    except (ValueError, TypeError):
        raise HTTPException(status_code=500, detail="bad request")
    return {"ok": True}


@app.get("/api/mybooks/{book_id}/words")
def get_mybook_words(book_id: int):
    words = buddy.book_word_list(book_id)
    if words is None:
        raise HTTPException(status_code=404, detail="not found")
    return {"words": words}


@app.post("/api/word/study")
def post_study_word(body: StudyWordIn):
    """把读书时选中的词加入背词。词库里没有、又没有带释义时由模型补全。"""
    try:
        fields = {"phonetic": body.phonetic, "pos": body.pos, "meaning": body.meaning}
        return buddy.study_word(body.word, body.book_id, fields, body.sentence)
    except llm.ModelError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except LookupError:
        raise HTTPException(status_code=404, detail="not found")
    except (ValueError, TypeError):
        raise HTTPException(status_code=500, detail="bad request")


@app.get("/api/study-graph")
def get_study_graph():
    """个人学习图谱：背过的词、收藏的句子、带笔记的标注和它们之间的连线。"""
    return buddy.study_graph()


@app.get("/api/vocab/locate/{word_id}")
def get_vocab_locate(word_id: int):
    """一个词在词库里的位置，供词库页面按词号定位。"""
    found = buddy.vocab_locate(word_id)
    if found is None:
        raise HTTPException(status_code=404, detail="not found")
    return found


@app.get("/api/vocab/graph")
def get_vocab_graph():
    """知识图谱用的全部单词：编号、拼写、释义、所属词书和是否学过。"""
    return buddy.vocab_graph()


@app.get("/api/vocab/relations")
def get_vocab_relations(word_id: int):
    """一个词的词根词缀关系：它自己的派生、前缀、后缀、词源词根，以及和它相连的词库里的词。"""
    found = buddy.vocab_relations(word_id)
    if found is None:
        raise HTTPException(status_code=404, detail="not found")
    return found

# ---------- 原型静态页面：挂在根路径，放在接口之后，避免抢掉 /api/ 的请求 ----------
app.mount("/", StaticFiles(directory=PROTOTYPE_DIR, html=True), name="prototype")
