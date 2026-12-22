"""HTTP 接口层（FastAPI）。

这里只做三件事：解析请求、调用 english_buddy.py 里的业务函数、把结果转成 JSON 返回。
算法在 english_buddy.py，数据库操作在 db/，本文件不写 SQL。

接口路径和出错格式沿用迁移前的 http.server 版本：出错时返回 {"error": ...}，
找不到为 404，其余为 500。
"""

import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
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


# ---------- 原型静态页面：挂在根路径，放在接口之后，避免抢掉 /api/ 的请求 ----------
app.mount("/", StaticFiles(directory=PROTOTYPE_DIR, html=True), name="prototype")
