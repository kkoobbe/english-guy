"""接口层测试：用 FastAPI 自带的测试客户端请求各路由。

测试库是临时目录里的 SQLite 文件，不使用 app/english_buddy.db。
必须在导入 api 之前设置环境变量，所以这几行写在导入之前。
"""

import csv
import json
import os
import re
import sys
import tempfile
import threading
import time

import pytest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)
TMP_DIR = tempfile.mkdtemp(prefix="english_buddy_test_")
os.environ["ENGLISH_BUDDY_DB_URL"] = "sqlite:///" + os.path.join(TMP_DIR, "test.db")

from fastapi.testclient import TestClient                                     # noqa: E402
from sqlalchemy import select                                                   # noqa: E402

import db                                                                     # noqa: E402
import english_buddy                                                          # noqa: E402
import llm                                                                        # noqa: E402
from api import app                                                           # noqa: E402

english_buddy.init_db()
client = TestClient(app)


def test_uses_temp_database():
    path = db.Session.kw["bind"].url.database
    assert path.startswith(TMP_DIR)
    assert not path.startswith(APP_DIR)


def test_deck_returns_cards():
    res = client.get("/api/deck")
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == len(body["deck"]) > 0
    assert {"id", "head", "meaning", "state"} <= set(body["deck"][0])
    assert "new" in {card["state"] for card in body["deck"]}


def test_review_saves_state():
    word_id = client.get("/api/deck").json()["deck"][0]["id"]
    res = client.post("/api/review", json={"word_id": word_id, "rating": 3})
    assert res.status_code == 200
    body = res.json()
    assert {"next_due", "interval", "stability"} <= set(body)
    saved = db.user_word(1, word_id)
    assert saved is not None and saved["state"] != "new"
    assert saved["due"] == body["next_due"]


def test_review_rating_is_clamped():
    res = client.post("/api/review", json={"word_id": 2, "rating": 9})
    assert res.status_code == 200
    assert "next_due" in res.json()


def test_review_missing_field():
    res = client.post("/api/review", json={})
    assert res.status_code == 500
    assert res.json()["error"] == "'word_id'"


def test_profile_defaults_then_update():
    res = client.post("/api/profile", json={})
    assert res.status_code == 200 and res.json() == {"ok": True}
    user = client.get("/api/state").json()["user"]
    assert (user["exam"], user["industry"], user["daily_new"]) == ("cet6", "manufacturing", 10)

    res = client.post("/api/profile", json={"exam": "ielts", "interests": "ai,chips", "daily_new": 5})
    assert res.status_code == 200
    user = client.get("/api/state").json()["user"]
    assert (user["exam"], user["interests"], user["daily_new"]) == ("ielts", "ai,chips", 5)


def test_articles_list():
    res = client.get("/api/articles")
    assert res.status_code == 200
    body = res.json()
    assert body["articles"] and body["target_count"] >= 0
    first = body["articles"][0]
    assert {"id", "title", "content", "score", "hits", "reasons"} <= set(first)
    assert body["articles"] == sorted(body["articles"], key=lambda a: -a["score"])


def test_article_detail_and_exercises():
    article_id = client.get("/api/articles").json()["articles"][0]["id"]
    res = client.get(f"/api/article/{article_id}")
    assert res.status_code == 200
    body = res.json()
    assert body["id"] == article_id and body["content"] and isinstance(body["hits"], list)

    res = client.get(f"/api/article/{article_id}/exercises")
    assert res.status_code == 200
    body = res.json()
    assert {"set_id", "article", "target_words", "exercises"} <= set(body)
    assert {e["type"] for e in body["exercises"]} <= {"cloze", "tf", "meaning", "speaking"}
    for e in body["exercises"]:
        assert {"eid", "type", "title", "stem"} <= set(e)
        assert "answer" not in e
        if e["type"] != "speaking":
            assert e["options"] and e["explain"]
        else:
            assert "options" not in e and "explain" not in e


def test_article_not_found():
    res = client.get("/api/article/999999")
    assert res.status_code == 404 and res.json() == {"error": "not found"}
    res = client.get("/api/article/999999/exercises")
    assert res.status_code == 404 and res.json() == {"error": "not found"}


def test_unknown_route():
    assert client.get("/api/nope").status_code == 404
    assert client.get("/api/nope").json() == {"error": "no route"}


def test_static_pages():
    for path in ("/", "/index.html", "/styles.css", "/mock.js", "/api.js", "/vocab.html"):
        res = client.get(path)
        assert res.status_code == 200, path
    home = client.get("/").text
    assert "今日" in home
    assert client.get("/no-such-file.css").status_code == 404


def test_fetch_status():
    res = client.get("/api/fetch/status")
    assert res.status_code == 200
    assert {"running", "added", "error", "articles"} <= set(res.json())


def _write_csv(name, rows):
    path = os.path.join(TMP_DIR, name)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["word", "phonetic", "translation", "pos", "tag", "exchange", "frq", "collins", "oxford"],
        )
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_ingest_maps_tags_skips_the_rest_and_omits_frequency():
    path = _write_csv("sample.csv", [
        {"word": "zzlexalpha", "phonetic": "/æ/", "translation": "阿尔法", "pos": "n",
         "tag": "cet4 ky", "exchange": "s:zzlexalphas", "frq": "12", "collins": "5", "oxford": "1"},
        {"word": "greonly", "phonetic": "/g/", "translation": "只属于 GRE", "pos": "n",
         "tag": "gre", "exchange": "", "frq": "1", "collins": "0", "oxford": "0"},
        {"word": "9lives", "phonetic": "/n/", "translation": "不合法", "pos": "n",
         "tag": "cet4", "exchange": "", "frq": "0", "collins": "0", "oxford": "0"},
    ])
    summary = english_buddy.ingest_file(path, "ecdict-1.0.28")
    assert summary["inserted"] == 1
    assert summary["skipped_no_exam"] == 1
    assert summary["skipped_bad_head"] == 1
    assert summary["raw_tags"]["ky"] == 1
    assert summary["source_version"] == "ecdict-1.0.28"
    from sqlalchemy import select
    with db.Session() as session:
        word = session.scalar(select(db.Word).where(db.Word.head == "zzlexalpha"))
        assert word is not None
        assert word.exams == "cet4 kaoyan"
        assert word.frq is None
        assert word.source == "ECDICT"
        assert word.source_version == "ecdict-1.0.28"
        assert session.scalar(select(db.Word).where(db.Word.head == "greonly")) is None


def test_ingest_merges_existing_head_and_keeps_review():
    first = _write_csv("merge-1.csv", [
        {"word": "zzmerge", "phonetic": "/m/", "translation": "第一义", "pos": "n",
         "tag": "cet4", "exchange": "", "frq": "3", "collins": "1", "oxford": "0"},
    ])
    english_buddy.ingest_file(first, "v1")
    from sqlalchemy import select
    with db.Session() as session:
        word_id = session.scalar(select(db.Word.id).where(db.Word.head == "zzmerge"))
    db.save_review(1, word_id, {"state": "review", "stability": 2, "difficulty": 3, "reps": 1, "lapses": 0},
                   "2026-12-20", "2026-12-16T00:00:00")
    second = _write_csv("merge-2.csv", [
        {"word": "zzmerge", "phonetic": "/m2/", "translation": "第二义", "pos": "n",
         "tag": "cet6", "exchange": "s:zzmerges", "frq": "9", "collins": "2", "oxford": "1"},
    ])
    summary = english_buddy.ingest_file(second, "v2")
    assert summary["updated"] == 1
    saved = db.user_word(1, word_id)
    assert saved["reps"] == 1 and saved["state"] == "review"
    with db.Session() as session:
        word = session.scalar(select(db.Word).where(db.Word.id == word_id))
        assert word.meaning == "第二义"
        assert word.phonetic == "/m2/"
        assert word.exams == "cet4 cet6"
        assert word.frq is None
        assert word.source_version == "v2"


def test_ingest_rejects_non_csv_and_exam_argument(capsys):
    assert english_buddy.ingest_file(os.path.join(TMP_DIR, "words.json")) is None
    old = sys.argv
    sys.argv = ["english_buddy.py", "ingest", "ecdict.csv", "cet4"]
    try:
        english_buddy.main()
    finally:
        sys.argv = old
    assert "不是考试标签" in capsys.readouterr().out


def test_books_list_pagination_and_unknown_exam():
    res = client.get("/api/books")
    assert res.status_code == 200
    exams = {item["id"]: item for item in res.json()}
    assert set(exams) == {"cet4", "cet6", "kaoyan", "ielts", "toefl"}
    cet4 = exams["cet4"]["books"][0]
    assert cet4["id"] == "cet4" and cet4["title"] == "四级"
    assert cet4["total"] >= 1 and cet4["learned"] >= 1

    first = client.get("/api/books/cet4/words?limit=1&offset=0")
    second = client.get("/api/books/cet4/words?limit=1&offset=1")
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["total"] > 1
    assert first.json()["words"][0]["head"] != second.json()["words"][0]["head"]
    assert first.json()["words"][0]["example"] == ""
    assert client.get("/api/books/gre/words").status_code == 404


def test_new_words_follow_head_order():
    path = _write_csv("order.csv", [
        {"word": "aaalex", "phonetic": "", "translation": "测试词", "pos": "n",
         "tag": "cet4", "exchange": "", "frq": "1", "collins": "0", "oxford": "0"},
    ])
    english_buddy.ingest_file(path, "order")
    heads = [word["head"] for word in db.new_words(1, "cet4", 5)]
    assert heads[0] == "aaalex"
    assert heads == sorted(heads)


# ---------- 练习题：保存、判分、放回队列 ----------
def _stored_set(set_id):
    """从测试数据库里读出保存的题（含答案）。"""
    return db.exercise_set_by_id(set_id)["payload"]["exercises"]


def test_exercise_set_is_saved_until_renewed():
    first = client.get("/api/article/1/exercises").json()
    second = client.get("/api/article/1/exercises").json()
    assert second["set_id"] == first["set_id"]
    assert second["exercises"] == first["exercises"]

    res = client.post("/api/article/1/exercises")
    assert res.status_code == 200
    renewed = res.json()
    assert renewed["set_id"] != first["set_id"]
    after = client.get("/api/article/1/exercises").json()
    assert after == renewed
    assert not any("answer" in e for e in renewed["exercises"])


def test_exercise_answer_right_wrong_repeated_missing():
    set_id = client.post("/api/article/1/exercises").json()["set_id"]
    stored = _stored_set(set_id)
    choice = next(e for e in stored if e["type"] == "cloze")

    body = {"set_id": set_id, "eid": choice["eid"], "answer": choice["answer"]}
    res = client.post("/api/exercise/answer", json=body)
    assert res.status_code == 200
    assert res.json()["correct"] is True
    assert res.json()["answer"] == choice["options"][choice["answer"]]

    # 重复提交：按第一次的选择返回结果，不再写入答题记录
    before = db.answered_choices(1, set_id)
    res = client.post("/api/exercise/answer", json={**body, "answer": (choice["answer"] + 1) % 4})
    assert res.status_code == 200
    assert res.json()["correct"] is True and res.json()["repeated"] is True
    assert db.answered_choices(1, set_id) == before

    wrong = next(e for e in stored if e["type"] != "speaking" and e["eid"] != choice["eid"])
    res = client.post("/api/exercise/answer", json={
        "set_id": set_id, "eid": wrong["eid"], "answer": (wrong["answer"] + 1) % len(wrong["options"])})
    assert res.status_code == 200
    assert res.json()["correct"] is False
    assert res.json()["explain"]
    assert db.answered_choices(1, set_id)[wrong["eid"]] == (wrong["answer"] + 1) % len(wrong["options"])

    res = client.post("/api/exercise/answer", json={"set_id": set_id, "eid": "zz", "answer": 0})
    assert res.status_code == 404 and res.json() == {"error": "not found"}


def test_due_today_puts_word_in_deck():
    deck = client.get("/api/deck").json()["deck"]
    new_word = next(c for c in deck if c["state"] == "new")
    client.post("/api/review", json={"word_id": 1, "rating": 3})
    learned_before = db.user_word(1, 1)

    for word_id in (new_word["id"], 1):
        res = client.post(f"/api/word/{word_id}/due-today")
        assert res.status_code == 200 and res.json() == {"ok": True, "word_id": word_id}
    cards = {c["id"]: c for c in client.get("/api/deck").json()["deck"]}
    assert cards[new_word["id"]]["state"] != "new"
    assert 1 in cards and cards[1]["state"] == learned_before["state"]
    learned_after = db.user_word(1, 1)
    for field in ("stability", "difficulty", "reps", "lapses"):
        assert learned_after[field] == learned_before[field]

    assert client.post("/api/word/999999/due-today").status_code == 404


# ---------- 查词 ----------
def test_word_lookup():
    res = client.get("/api/word/factories")
    assert res.status_code == 200
    body = res.json()
    assert body["found"] is True and body["head"] == "factory"
    assert body["meaning"] and body["examples"] and len(body["examples"]) <= 3
    assert all(re.search(r"factor\w*", s, re.I) for s in body["examples"])

    # 词库里有、但已保存的文章里没有：不显示例句
    body = client.get("/api/word/emissions").json()
    assert body["found"] is True and body["head"] == "emission" and body["examples"] == []

    # 词库里没有：不返回错误状态码
    res = client.get("/api/word/xyzzyq")
    assert res.status_code == 200 and res.json() == {"found": False, "form": "xyzzyq"}


# ---------- 收藏、略过、再次推荐、来源比例 ----------
def test_favorite():
    res = client.post("/api/article/1/favorite", json={"favorite": True})
    assert res.status_code == 200 and res.json() == {"ok": True}
    first = client.get("/api/articles").json()["articles"][0]
    assert first["id"] == 1 and first["favorite"] is True

    assert client.post("/api/article/1/favorite", json={"favorite": False}).json() == {"ok": True}
    assert all(a["favorite"] is False for a in client.get("/api/articles").json()["articles"])

    res = client.post("/api/article/999999/favorite", json={"favorite": True})
    assert res.status_code == 404 and res.json() == {"error": "not found"}


def test_skip_and_restore(monkeypatch):
    monkeypatch.setattr(english_buddy, "start_bg_fetch", lambda: True)
    ids = [a["id"] for a in client.get("/api/articles").json()["articles"]]
    client.post("/api/article/1/favorite", json={"favorite": True})

    res = client.post("/api/articles/skip")
    assert res.status_code == 200 and res.json() == {"ok": True, "skipped": len(ids) - 1}
    assert [a["id"] for a in client.get("/api/articles").json()["articles"]] == [1]
    skipped = [i for i in ids if i != 1]
    for article_id in skipped:
        assert all(a["id"] != article_id for a in client.get("/api/articles").json()["articles"])
        # 略过的文章照常可以打开和收藏
        assert client.get(f"/api/article/{article_id}").status_code == 200
        assert client.post(f"/api/article/{article_id}/favorite", json={"favorite": True}).status_code == 200

    assert client.post("/api/articles/restore").json() == {"ok": True}
    restored = client.get("/api/articles").json()["articles"]
    assert set(ids) <= {a["id"] for a in restored}
    # 已收藏的排在最前
    favorites = [a["favorite"] for a in restored]
    assert favorites == sorted(favorites, reverse=True)


def test_gen_ratio():
    assert client.get("/api/state").json()["gen_ratio"] == 50
    assert client.post("/api/profile", json={"gen_ratio": 25}).status_code == 200
    assert client.get("/api/state").json()["gen_ratio"] == 25
    client.post("/api/profile", json={"gen_ratio": 33})
    assert client.get("/api/state").json()["gen_ratio"] == 33
    client.post("/api/profile", json={"gen_ratio": 0})
    assert client.get("/api/state").json()["gen_ratio"] == 0
    client.post("/api/profile", json={"gen_ratio": 101})
    assert client.get("/api/state").json()["gen_ratio"] == 50
    client.post("/api/profile", json={"gen_ratio": 100})
    assert client.get("/api/state").json()["gen_ratio"] == 100
    # 不传时保持原值
    client.post("/api/profile", json={})
    assert client.get("/api/state").json()["gen_ratio"] == 100


# ---------- 背词难度 ----------
def test_study_difficulty():
    assert client.get("/api/state").json()["study_difficulty"] == "easy"     # 默认值

    res = client.post("/api/profile", json={"study_difficulty": "medium"})
    assert res.status_code == 200 and res.json() == {"ok": True}
    assert client.get("/api/state").json()["study_difficulty"] == "medium"

    for value in ("hard", "easy"):
        client.post("/api/profile", json={"study_difficulty": value})
        assert client.get("/api/state").json()["study_difficulty"] == value


def test_profile_partial_submit_keeps_other_preferences():
    client.post("/api/profile", json={"exam": "ielts", "industry": "education", "interests": "ai,chips", "daily_new": 5})
    client.post("/api/profile", json={"study_difficulty": "hard"})
    client.post("/api/profile", json={"gen_ratio": 20})
    state = client.get("/api/state").json()
    user = state["user"]
    assert (user["exam"], user["industry"], user["interests"], user["daily_new"]) == ("ielts", "education", "ai,chips", 5)
    assert (state["study_difficulty"], state["gen_ratio"]) == ("hard", 20)


def test_study_difficulty_invalid_saves_nothing():
    before = client.get("/api/state").json()
    res = client.post("/api/profile", json={
        "study_difficulty": "impossible", "exam": "toefl", "daily_new": 12, "gen_ratio": 80,
    })
    assert res.status_code == 500 and "error" in res.json()
    after = client.get("/api/state").json()
    assert after["study_difficulty"] == before["study_difficulty"]
    assert after["user"] == before["user"]
    assert after["gen_ratio"] == before["gen_ratio"]
    # 超出范围的来源比例仍按 50 保存，难度不受影响
    client.post("/api/profile", json={"gen_ratio": 101})
    assert client.get("/api/state").json()["study_difficulty"] == before["study_difficulty"]


# ---------- 模型功能：用假的模型调用代替真实请求，不访问网络 ----------
def _counting(fake):
    """包一层计数器，记录模型函数被调用了多少次。"""
    calls = []

    def wrapper(*args):
        calls.append(args)
        return fake(*args)

    wrapper.calls = calls
    return wrapper


def test_ai_word_answer_and_cache(monkeypatch):
    fake = _counting(lambda word: {"head": word, "phonetic": "/s/", "pos": "n.", "meaning": "机缘巧合", "example": "What serendipity!"})
    monkeypatch.setattr(english_buddy.llm, "explain_word", fake)
    first = client.post("/api/ai/word", json={"word": "Serendipity"})
    second = client.post("/api/ai/word", json={"word": "serendipity"})
    assert first.status_code == second.status_code == 200
    body = first.json()
    assert body["found"] is True and body["source"] == "model"
    assert body["meaning"] == "机缘巧合" and body["example"] == "What serendipity!"
    assert second.json() == body
    assert len(fake.calls) == 1                        # 第二次命中缓存，模型只被调用一次
    assert db.get_model_answer("word", english_buddy._answer_key("serendipity"))["input_text"] == "serendipity"


def test_ai_word_not_a_word(monkeypatch):
    monkeypatch.setattr(english_buddy.llm, "explain_word", _counting(lambda word: None))
    res = client.post("/api/ai/word", json={"word": "asdfghjkl"})
    assert res.status_code == 200 and res.json() == {"found": False, "form": "asdfghjkl"}


def test_ai_text_actions_do_not_share_cache(monkeypatch):
    fake = _counting(lambda action, text: f"{action} 的结果")
    monkeypatch.setattr(english_buddy.llm, "handle_text", fake)
    text = "Factories emit carbon dioxide."
    for action in ("translate", "explain"):
        res = client.post("/api/ai/text", json={"action": action, "text": text})
        assert res.status_code == 200
        assert res.json() == {"ok": True, "action": action, "text": text, "result": f"{action} 的结果"}
    assert sorted(call[0] for call in fake.calls) == ["explain", "translate"]
    # 同样的请求再来一次，命中缓存
    client.post("/api/ai/text", json={"action": "translate", "text": text})
    assert len(fake.calls) == 2


def test_ai_not_configured(monkeypatch):
    posts = []
    monkeypatch.setattr(english_buddy.llm, "api_key", lambda: "")
    monkeypatch.setattr(english_buddy.llm.requests, "post", lambda *a, **k: posts.append(a))
    res = client.post("/api/ai/word", json={"word": "uncachedword"})
    assert res.status_code == 503 and res.json() == {"error": "model not configured"}
    assert posts == []                                 # 没有配置密钥时不发出请求


def test_ai_model_error(monkeypatch):
    def fail(action, text):
        raise llm.ModelError("model unavailable")
    monkeypatch.setattr(english_buddy.llm, "handle_text", fail)
    res = client.post("/api/ai/text", json={"action": "translate", "text": "Hello there."})
    assert res.status_code == 503 and res.json() == {"error": "model unavailable"}
    # 模型出错不影响其他接口
    assert client.get("/api/state").status_code == 200


def test_ai_bad_request_never_calls_model(monkeypatch):
    fake = _counting(lambda word: {"head": word})
    monkeypatch.setattr(english_buddy.llm, "explain_word", fake)
    monkeypatch.setattr(english_buddy.llm, "handle_text", fake)
    long_text = "a" * 2001
    for route, body in (
        ("/api/ai/word", {"word": "not a word!"}),
        ("/api/ai/word", {"word": ""}),
        ("/api/ai/word", {}),
        ("/api/ai/text", {"action": "translate", "text": ""}),
        ("/api/ai/text", {"action": "rewrite", "text": "hello"}),
        ("/api/ai/text", {"action": "translate", "text": long_text}),
    ):
        res = client.post(route, json=body)
        assert res.status_code == 500, (route, body)
        assert res.json()["error"] in ("bad request", "'word'"), (route, body)
    assert fake.calls == []


# ---------- 上传的书：解析、标注、删除、加入背词 ----------
def _make_pdf(pages, blank=False) -> bytes:
    """生成一个只有文字的小 PDF。pages 的每一项是一页的文字行，每行是 (文字, 横坐标)。"""
    import io
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    for lines in pages:
        page = writer.add_blank_page(width=300, height=200)
        if blank:
            continue
        stream = DecodedStreamObject()
        y = 170
        parts = []
        for text, x in lines:
            parts.append(f"1 0 0 1 {x} {y} Tm ({text}) Tj")
            y -= 14
        stream.set_data(("BT /F1 12 Tf " + " ".join(parts) + " ET").encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _line(text, x0=20, x1=280, i=0):
    return {"text": text, "x0": x0, "x1": x1, "top": i * 14, "bottom": i * 14 + 12}


@pytest.fixture
def book_dir(monkeypatch):
    """上传的文件写到测试用的临时目录，不碰仓库的 data/books/。"""
    path = os.path.join(TMP_DIR, "books")
    monkeypatch.setattr(english_buddy, "BOOK_DIR", path)
    return path


def _upload(data, name="My%20Book.pdf", status=200):
    res = client.post("/api/mybooks", content=data, headers={"Content-Type": "application/pdf", "X-Filename": name})
    assert res.status_code == status, res.text
    return res.json()


def _wait_parsed(book_id, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        book = client.get(f"/api/mybooks/{book_id}").json()
        if book["status"] != "parsing":
            return book
        time.sleep(0.05)
    raise AssertionError("the book was not parsed in time")


def test_clean_lines_merges_split_first_letter():
    assert english_buddy.clean_lines([_line("A", i=0), _line("FTER the war", i=1)]) == "After the war"


def test_clean_lines_joins_hyphenated_word():
    lines = [_line("He was very care-", i=0), _line("ful with it.", i=1)]
    assert english_buddy.clean_lines(lines) == "He was very careful with it."


def test_clean_lines_drops_page_number():
    assert english_buddy.clean_lines([_line("Some text line", i=0), _line("12", i=1)]) == "Some text line"


def test_clean_lines_starts_paragraph_on_indent():
    lines = [_line("First para line one", i=0), _line("Second para starts", x0=40, i=1)]
    assert english_buddy.clean_lines(lines) == "First para line one\n\nSecond para starts"


def test_upload_pdf_parses_in_background(book_dir):
    data = _make_pdf([[("Hello reading world", 20)], [("Second page text", 20)]])
    book = _upload(data)
    assert book["status"] in ("parsing", "ready") and book["title"] == "My Book"
    assert os.listdir(book_dir) == [os.path.basename(book["file_path"])]
    ready = _wait_parsed(book["id"])
    assert ready["status"] == "ready" and ready["progress"] == 100 and ready["page_count"] == 2
    # 没有目录的书整本是一章
    assert [(c["title"], c["level"], c["start_page"]) for c in ready["chapters"]] == [("全文", 1, 1)]
    # 只返回起始页码之间的页面
    pages = client.get(f"/api/mybooks/{book['id']}/pages?from=2&to=2").json()["pages"]
    assert [p["page_no"] for p in pages] == [2] and pages[0]["text"] == "Second page text"
    assert client.delete(f"/api/mybooks/{book['id']}").json() == {"ok": True}
    assert os.listdir(book_dir) == []                                   # 文件一并删除


def test_upload_rejects_unsupported_files(book_dir):
    blank = _make_pdf([[]], blank=True)
    before = [b["id"] for b in client.get("/api/mybooks").json()["books"]]
    for data, reason in ((b"not a pdf at all", "请选择 PDF 文件"),
                         (blank, "图片版"),
                         (b"%PDF-" + b"0" * (english_buddy.MAX_BOOK_BYTES + 1), "文件超过 50 MB")):
        res = client.post("/api/mybooks", content=data)
        assert res.status_code == 400 and reason in res.json()["error"], reason
    assert [b["id"] for b in client.get("/api/mybooks").json()["books"]] == before
    assert not os.path.exists(book_dir) or os.listdir(book_dir) == []


def test_book_layout_on_upload_and_change(book_dir):
    data = _make_pdf([[("Hello reading world", 20)], [("Second page text", 20)]])
    default = _upload(data, name="A.pdf")
    assert default["layout"] == "original"                                      # 不传按原文样式
    bilingual = client.post("/api/mybooks?layout=bilingual", content=data,
                            headers={"Content-Type": "application/pdf", "X-Filename": "B.pdf"})
    assert bilingual.status_code == 200 and bilingual.json()["layout"] == "bilingual"
    _wait_parsed(bilingual.json()["id"])
    assert [b["layout"] for b in client.get("/api/mybooks").json()["books"]] == ["bilingual", "original"]

    bid = default["id"]
    # 改为对照样式后，书里的高亮和阅读位置都还在
    _wait_parsed(bid)
    page = client.get(f"/api/mybooks/{bid}/pages?from=1&to=1").json()["pages"][0]["text"]
    client.post(f"/api/mybooks/{bid}/marks", json={
        "page_no": 1, "start": 0, "end": 5, "color": "yellow", "note": "", "text": page[:5]})
    client.put(f"/api/mybooks/{bid}/position", json={"page_no": 2})
    changed = client.patch(f"/api/mybooks/{bid}/layout", json={"layout": "bilingual"})
    assert changed.status_code == 200 and changed.json()["layout"] == "bilingual"
    book = client.get(f"/api/mybooks/{bid}").json()
    assert book["layout"] == "bilingual" and book["position_page"] == 2 and len(book["marks"]) == 1

    assert client.patch(f"/api/mybooks/{bid}/layout", json={"layout": "fancy"}).status_code == 400
    assert client.get(f"/api/mybooks/{bid}").json()["layout"] == "bilingual"      # 取值不对时样式不变
    assert client.post("/api/mybooks?layout=fancy", content=data).status_code == 400
    assert client.patch("/api/mybooks/999999/layout", json={"layout": "bilingual"}).status_code == 404


def _row(text, top, size=14.4, font="Regular", x1=500, x0=72):
    return {"text": text, "x0": x0, "x1": x1, "top": top, "bottom": top + 12,
            "chars": [{"text": "a", "size": size, "fontname": font, "x0": x0, "x1": x1} for _ in text]}


def test_page_layout_types_and_figures():
    # x1=300 的行比整行短，是段落的最后一行，下一行另起一段；x0=100 的行有缩进，也是新的一段
    rows = [_row("Body text that goes on for a while and ends here.", 100, x1=300),
            _row("WHY SMALL HABITS MAKE A BIG DIFFERENCE", 140, font="Bold", x1=300),
            _row("Body text under the heading.", 180, x1=300),
            _row("Problem phase", 250, size=5.8), _row("1. Cue: You wake up.", 262, size=5.8, x0=100, x1=300),
            _row("Body text after the table.", 320, x1=300),
            _row("FIGURE 9: Before a habit is learned (A)", 400, size=5.8),
            _row("after a cue is recognized.", 412, size=5.8, x1=300),
            _row("Notes and index pages look like this.", 440, size=5.8)]
    rects = [{"top": 248, "bottom": 266, "x0": 286, "x1": 355}]
    images = [{"x0": 10, "top": 20, "x1": 50, "bottom": 60},             # 很小的标志
              {"x0": 72, "top": 20, "x1": 500, "bottom": 90},            # 很扁的装饰横条
              {"x0": 100, "top": 500, "x1": 480, "bottom": 640}]         # 真正的图
    item = english_buddy._page_layout(1, rows, 14.4, images, rects, 612, 792)
    assert item["blocks"]["types"] == ["body", "heading", "body", "figure", "figure", "body", "caption", "small"]
    assert [f["file"] for f in item["blocks"]["figures"]] == ["1-1.png", "1-2.png"]
    assert [f["before"] for f in item["blocks"]["figures"]] == [5, 8]     # 表格在正文之前，图在最后
    # 段落的划分和文字与 clean_lines 完全相同
    assert item["text"] == english_buddy.clean_lines(rows)
    assert english_buddy._para_kind("Habits + Deliberate Practice = Mastery", 14.4, 0, 14.4) == "heading"
    assert english_buddy._para_kind("Twenty-six degrees.", 14.4, 0, 14.4) == ""
    assert english_buddy._para_kind("CHAPTER 2", 5.8, 1, 14.4) == ""      # 小字不当标题


def test_relayout_keeps_text_and_blocks_on_mismatch(book_dir, monkeypatch):
    book = _wait_parsed(_upload(_make_pdf([[("Hello reading world", 20)], [("Second page text", 20)]]))["id"])
    bid = book["id"]
    before = client.get(f"/api/mybooks/{bid}/pages?from=1&to=2").json()["pages"]
    assert before[0]["blocks"] == {"types": ["body"], "figures": []}
    client.post(f"/api/mybooks/{bid}/marks", json={
        "page_no": 1, "start": 0, "end": 5, "color": "yellow", "note": "", "text": before[0]["text"][:5]})
    result = english_buddy.relayout_book(bid)
    assert result == {"ok": True, "pages": [], "figures": 0}
    assert client.get(f"/api/mybooks/{bid}/pages?from=1&to=2").json()["pages"] == before
    # 重新解析后文字对不上时不保存
    changed = {"page_no": 1, "text": "Something else", "blocks": {"types": ["body"], "figures": []}}
    monkeypatch.setattr(english_buddy, "parse_pdf",
                        lambda path, progress=None: {"pages": [changed], "page_count": 2})
    assert english_buddy.relayout_book(bid) == {"ok": False, "pages": [1, 2], "figures": 0}
    assert client.get(f"/api/mybooks/{bid}/pages?from=1&to=2").json()["pages"] == before
    assert len(client.get(f"/api/mybooks/{bid}").json()["marks"]) == 1
    with pytest.raises(LookupError):
        english_buddy.relayout_book(999999)
    # 图片文件：文件名不对、书不存在或文件不存在都是 404
    assert client.get(f"/api/mybooks/{bid}/figures/1-1.png").status_code == 404
    assert client.get(f"/api/mybooks/{bid}/figures/x.png").status_code == 404
    assert client.get("/api/mybooks/999999/figures/1-1.png").status_code == 404


def test_marks_position_and_delete_keeps_excerpts(book_dir):
    data = _make_pdf([[("Hello reading world", 20), ("Second line here", 20)]])
    book = _wait_parsed(_upload(data)["id"])
    bid, title = book["id"], book["title"]
    body = {"kind": "highlight", "page_no": 1, "start": 0, "end": 5, "color": "blue", "note": "", "text": "Hello"}
    res = client.post(f"/api/mybooks/{bid}/marks", json=body)
    assert res.status_code == 200, res.text
    mark = res.json()
    assert (mark["kind"], mark["color"], mark["book_title"]) == ("highlight", "blue", title)
    excerpt = client.post(f"/api/mybooks/{bid}/marks", json={**body, "kind": "excerpt", "color": None, "text": "world",
                                                            "start": 14, "end": 19})
    assert excerpt.status_code == 200, excerpt.text
    excerpt = excerpt.json()
    # 位置或文字对不上、颜色不合法时拒绝
    for bad in ({**body, "end": 999}, {**body, "text": "Byebye"}, {**body, "color": "pink"}, {**body, "kind": "note"}):
        res = client.post(f"/api/mybooks/{bid}/marks", json=bad)
        assert res.status_code == 500 and res.json()["error"] == "bad request"
    patched = client.patch(f"/api/mybooks/{bid}/marks/{mark['id']}", json={"color": "red", "note": "很重要"}).json()
    assert (patched["color"], patched["note"]) == ("red", "很重要")
    assert client.put(f"/api/mybooks/{bid}/position", json={"page_no": 1}).json() == {"ok": True}
    assert client.get(f"/api/mybooks/{bid}").json()["position_page"] == 1
    # 修改颜色和笔记
    assert client.delete(f"/api/mybooks/{bid}/marks/{mark['id']}").status_code == 200

    assert client.delete(f"/api/mybooks/{bid}").json() == {"ok": True}
    assert client.get(f"/api/mybooks/{bid}").status_code == 404
    assert [m["kind"] for m in db.book_marks(1, bid)] == ["excerpt"]     # 高亮删除，收藏的句子保留
    assert db.book_words(1, bid) == []                                   # 生词清单删除
    assert bid not in [b["id"] for b in client.get("/api/mybooks").json()["books"]]
    assert client.get("/api/excerpts").status_code == 404                  # 收藏的句子列表接口已换成收藏夹
    kept = next(m for m in db.book_marks(1, bid) if m["id"] == excerpt["id"])
    assert (kept["book_title"], kept["text"]) == (title, "world")


# ---------- 整本书翻译 ----------
def _until(condition, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


class _FakeModel:
    """假的批量翻译：记下每一批收到的段落；gate 设置后第一批要等到它放行；bad_calls 里的几次调用返回不合格的内容。"""

    def __init__(self, bad_calls=()):
        self.calls, self.contexts, self.gate, self.bad_calls = [], [], None, set(bad_calls)

    def __call__(self, paras):
        self.calls.append([text for _, text, _ in paras])
        self.contexts.append([context for _, _, context in paras])
        if self.gate:
            self.gate.wait(15)
        if len(self.calls) - 1 in self.bad_calls:
            raise llm.ModelError("bad output")
        return ["译：" + text for _, text, _ in paras]


def _translate_book(book_dir):
    """一本两章三页的书：第 1 页末尾的段落接到第 2 页开头；第 2 页有一张图。"""
    bid = _wait_parsed(_upload(_make_pdf([[("Hello reading world", 20)], [("Second page text", 20)]]))["id"])["id"]
    pages = [
        {"page_no": 1, "text": "Chapter One\n\nThe story starts here and", "blocks": {"types": ["title", "body"], "figures": []}},
        {"page_no": 2, "text": "goes on after the page break. Second para.\n\nFigure text",
         "blocks": {"types": ["body", "figure"], "figures": [{"file": "2-1.png", "before": 1, "w": 10, "h": 10}]}},
        {"page_no": 3, "text": "Chapter Two\n\nLast words.", "blocks": {"types": ["title", "body"], "figures": []}},
    ]
    for p in pages:
        p["blocks"] = json.dumps(p["blocks"])
    db.finish_book_parse(bid, [{"title": "One", "level": 1, "start_page": 1}, {"title": "Two", "level": 1, "start_page": 3}], pages, 3)
    return bid


def _translate_status(bid):
    return client.get(f"/api/mybooks/{bid}/translate").json()


def test_llm_translate_batch_validates_output(monkeypatch):
    def answer(content):
        class Res:
            status_code = 200

            def json(self):
                return {"choices": [{"message": {"content": content}}]}
        monkeypatch.setattr(llm.requests, "post", lambda *a, **k: Res())

    answer('```json\n["甲", "乙"]\n```')
    assert llm.translate_batch([(1, "a", ""), (2, "b", "c")]) == ["甲", "乙"]
    for bad in ('["甲"]', '["甲", 1]', '["甲", " "]', '{"a": 1}', "not json"):
        answer(bad)
        with pytest.raises(llm.ModelError, match="bad output"):
            llm.translate_batch([(1, "a", ""), (2, "b", "")])


def test_translate_needs_key_and_existing_book(book_dir, monkeypatch):
    bid = _translate_book(book_dir)
    monkeypatch.setattr(llm, "api_key", lambda: "")
    assert client.post(f"/api/mybooks/{bid}/translate").status_code == 503    # 没有配置模型密钥：不开始
    assert _translate_status(bid) == {"status": "none", "done": 0, "total": 5, "error": ""}
    for path in ("translate", "translate/stop"):
        assert client.post(f"/api/mybooks/999999/{path}").status_code == 404
    assert client.get("/api/mybooks/999999/translate").status_code == 404


def test_translate_start_stop_resume_and_delete(book_dir, monkeypatch):
    bid = _translate_book(book_dir)
    fake = _FakeModel()
    monkeypatch.setattr(llm, "translate_batch", fake)
    monkeypatch.setattr(llm, "api_key", lambda: "test-key")
    assert _translate_status(bid)["total"] == 5                       # 跨页的两段各算一项，图里的字不翻
    fake.gate = threading.Event()
    assert client.post(f"/api/mybooks/{bid}/translate").json()["status"] == "translating"
    _until(lambda: fake.calls)
    again = client.post(f"/api/mybooks/{bid}/translate").json()
    assert again == {"status": "translating", "done": 0, "total": 5, "error": ""}   # 重复点击不产生第二个任务
    assert client.post(f"/api/mybooks/{bid}/translate/stop").status_code == 200
    fake.gate.set()
    stopped = _until(lambda: (s := _translate_status(bid))["status"] == "stopped" and s)
    assert stopped["done"] == 3 and len(fake.calls) == 1                # 做完当前这一批就停
    pages = client.get(f"/api/mybooks/{bid}/pages?from=1&to=3").json()["pages"]
    assert pages[0]["trans"] == ["译：Chapter One", "译：The story starts here and"]
    assert pages[1]["trans"] == ["译：goes on after the page break. Second para.", None]   # 后半段有自己的译文，图不翻
    assert pages[2]["trans"] == [None, None]
    assert pages[0]["text"] == "Chapter One\n\nThe story starts here and"
    # 再开始：从没有译文的地方继续，已有译文的不再翻译
    fake.gate = None
    client.post(f"/api/mybooks/{bid}/translate")
    final = _until(lambda: _translate_status(bid)["status"] == "done" and _translate_status(bid))
    assert final == {"status": "done", "done": 5, "total": 5, "error": ""}
    assert fake.calls == [["Chapter One", "The story starts here and", "goes on after the page break. Second para."],
                           ["Chapter Two", "Last words."]]                 # 分批不跨章节
    assert fake.contexts[0] == ["", "", "The story starts here and"]    # 后半段带着前半段作为上下文
    pages = client.get(f"/api/mybooks/{bid}/pages?from=1&to=3").json()["pages"]
    assert pages[2]["trans"] == ["译：Chapter Two", "译：Last words."]
    client.post(f"/api/mybooks/{bid}/translate")                        # 译文完整后再点：不调用模型
    _until(lambda: _translate_status(bid)["status"] == "done")
    assert len(fake.calls) == 2
    client.delete(f"/api/mybooks/{bid}")
    assert db.book_translations(bid) == {}                             # 删除书时译文一起删除
    assert client.get(f"/api/mybooks/{bid}/translate").status_code == 404


def test_translate_stops_with_error_and_keeps_finished_batches(book_dir, monkeypatch):
    bid = _translate_book(book_dir)
    fake = _FakeModel(bad_calls={1, 2})
    monkeypatch.setattr(llm, "translate_batch", fake)
    monkeypatch.setattr(llm, "api_key", lambda: "test-key")
    monkeypatch.setattr(english_buddy, "TRANSLATE_RETRY_WAIT", 0)
    client.post(f"/api/mybooks/{bid}/translate")
    failed = _until(lambda: _translate_status(bid)["status"] == "error" and _translate_status(bid))
    assert failed["done"] == 3 and failed["total"] == 5 and failed["error"]
    assert len(fake.calls) == 3                                         # 第二批重试一次后停下


# ---------- 收藏夹 ----------
LINE = "Ability to maintain and overpower temptation"
SECOND = "Second line here for a longer sentence"


def _collection_book(book_dir):
    """一本两页的书：第一页有两段文字。返回 (书号, 第一页的文字)。"""
    data = _make_pdf([[(LINE, 20), (SECOND, 40)], [("The third page here", 20)]])
    bid = _wait_parsed(_upload(data, "Col%20Book.pdf")["id"])["id"]
    return bid, client.get(f"/api/mybooks/{bid}/pages?from=1&to=1").json()["pages"][0]["text"]


def _new(name):
    res = client.post("/api/collections", json={"name": name})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _default():
    return next(c for c in client.get("/api/collections").json()["collections"] if c["is_default"])


def _collect(cid, bid, page_text, text, **extra):
    start = page_text.index(text)
    return client.post(f"/api/collections/{cid}/items", json={
        "text": text, "book_id": bid, "page_no": 1, "start": start, "end": start + len(text), **extra})


def _items(cid):
    return client.get(f"/api/collections/{cid}/items").json()["items"]


def _no_model(monkeypatch):
    """让两种模型调用都报错：这些用例里不应该调用模型。"""
    monkeypatch.setattr(llm, "explain_phrase", _fail_model)
    monkeypatch.setattr(english_buddy, "explain_word", _fail_model)


def test_collections_list_has_default_first(book_dir):
    res = client.get("/api/collections")
    assert res.status_code == 200
    first = res.json()["collections"][0]
    assert (first["name"], first["is_default"], first["item_count"]) == ("默认收藏夹", True, 0)
    a, b = _new("写作素材"), _new("常用词组")
    names = [c["name"] for c in client.get("/api/collections").json()["collections"]]
    assert names[:3] == ["默认收藏夹", "常用词组", "写作素材"]             # 默认排最前，其余新的在前
    assert all(c["item_count"] == 0 for c in client.get("/api/collections").json()["collections"] if c["id"] in (a, b))
    for cid in (a, b):
        assert client.delete(f"/api/collections/{cid}").status_code == 200


def test_create_collection_rejects_bad_names():
    dup = _new("重名检查")
    before = len(client.get("/api/collections").json()["collections"])
    for name in ("重名检查", "默认收藏夹", "", "   ", "多" * 41):
        res = client.post("/api/collections", json={"name": name})
        assert res.status_code == 400, name
    assert len(client.get("/api/collections").json()["collections"]) == before
    assert client.delete(f"/api/collections/{dup}").status_code == 200


def test_collect_word_phrase_sentence(book_dir, monkeypatch):
    bid, page = _collection_book(book_dir)
    cid = _new("写作素材")

    def fake_phrase(text, sentence):
        return {"meaning": "战胜诱惑", "note": "overpower 后面接名词"}

    calls = []
    monkeypatch.setattr(llm, "explain_phrase", lambda text, sentence: calls.append((text, sentence)) or fake_phrase(text, sentence))
    # 单词：词库里有释义，不调用模型
    _no_model(monkeypatch)
    res = _collect(cid, bid, page, "maintain")
    assert res.status_code == 200 and res.json()["already"] is False, res.text
    word = res.json()["item"]
    assert (word["kind"], word["meaning"]) == ("word", db.word_by_head("maintain").meaning)
    assert (word["sentence"], word["book_title"], word["page_no"], word["mark_id"]) == (LINE, "Col Book", 1, None)
    # 单词：词库里没有时由模型给出释义
    monkeypatch.setattr(english_buddy, "explain_word", lambda w: {"found": True, "meaning": "诱惑"})
    assert _collect(cid, bid, page, "temptation").json()["item"]["meaning"] == "诱惑"
    # 词组：调用模型，带上原句
    monkeypatch.setattr(llm, "explain_phrase", lambda text, sentence: calls.append((text, sentence)) or fake_phrase(text, sentence))
    res = _collect(cid, bid, page, "overpower temptation")
    assert (res.json()["item"]["kind"], res.json()["item"]["meaning"]) == ("phrase", "战胜诱惑")
    assert calls[-1] == ("overpower temptation", LINE)
    # 句子：不生成释义，书里有对应的虚线标注
    monkeypatch.setattr(llm, "explain_phrase", _fail_model)
    res = _collect(cid, bid, page, SECOND)
    sentence = res.json()["item"]
    assert (sentence["kind"], sentence["meaning"], sentence["sentence"]) == ("sentence", "", SECOND)
    assert sentence["mark_id"] in [m["id"] for m in db.book_marks(1, bid) if m["kind"] == "excerpt"]
    # 同一个收藏夹里重复收藏：不重复保存
    dup = _collect(cid, bid, page, SECOND).json()
    assert dup["already"] is True and dup["item"]["id"] == sentence["id"]
    assert [i["kind"] for i in _items(cid)] == ["sentence", "phrase", "word", "word"]
    # 带了翻译结果时直接保存，不调用模型
    res = _collect(cid, bid, page, "maintain and", meaning="一直维护")
    assert (res.status_code, res.json()["item"]["meaning"], res.json()["item"]["kind"]) == (200, "一直维护", "phrase")
    # 没有释义的内容之外，每条内容的字段齐全
    assert {"id", "collection_id", "kind", "text", "meaning", "sentence", "book_id", "book_title", "page_no",
            "start", "end", "mark_id", "created_at", "book_exists"} <= set(_items(cid)[0])


def test_collect_errors(book_dir, monkeypatch):
    bid, page = _collection_book(book_dir)
    cid = _new("出错检查")
    # 模型不可用：不保存
    monkeypatch.setattr(llm, "explain_phrase", _fail_model)
    res = _collect(cid, bid, page, "overpower temptation")
    assert res.status_code == 503 and _items(cid) == []
    # 书不存在、收藏夹不存在、文字不合法
    body = {"text": "maintain", "book_id": bid, "page_no": 1, "start": page.index("maintain"),
            "end": page.index("maintain") + 7}
    assert client.post("/api/collections/999999/items", json=body).status_code == 404
    assert client.get("/api/collections/999999/items").status_code == 404
    for bad in ({"text": "   "}, {"text": "Byebye"}, {"start": 0, "end": 2}, {"page_no": 0}, {"text": "x" * 1001},
                {"meaning": "长" * 1001}):
        res = client.post(f"/api/collections/{cid}/items", json={**body, **bad})
        assert res.status_code == 400, bad
    assert client.post(f"/api/collections/{cid}/items", json={**body, "book_id": 999999}).status_code == 404
    assert _items(cid) == []
    assert client.delete("/api/collections/items/999999").status_code == 404


def test_sentence_mark_follows_item(book_dir):
    bid, page = _collection_book(book_dir)
    cid = _new("标注联动")
    other = _new("另一个")
    item = _collect(cid, bid, page, SECOND).json()["item"]
    assert item["mark_id"] in [m["id"] for m in client.get(f"/api/mybooks/{bid}").json()["marks"]]
    # 同一句话收藏到第二个收藏夹：沿用书里的同一个标注
    again = _collect(other, bid, page, SECOND).json()["item"]
    assert again["mark_id"] == item["mark_id"]
    # 删除收藏内容：标注也消失
    assert client.delete(f"/api/collections/items/{item['id']}").json() == {"ok": True}
    assert item["mark_id"] in [m["id"] for m in client.get(f"/api/mybooks/{bid}").json()["marks"]]
    assert client.delete(f"/api/collections/items/{again['id']}").json() == {"ok": True}
    assert item["mark_id"] not in [m["id"] for m in client.get(f"/api/mybooks/{bid}").json()["marks"]]
    # 在书里删除标注：收藏内容也消失
    item = _collect(cid, bid, page, SECOND).json()["item"]
    assert client.delete(f"/api/mybooks/{bid}/marks/{item['mark_id']}").status_code == 200
    assert _items(cid) == []


def test_delete_collection_removes_items(book_dir):
    bid, page = _collection_book(book_dir)
    cid, default = _new("待删除"), _default()["id"]
    _collect(cid, bid, page, "maintain")
    sentence = _collect(cid, bid, page, SECOND).json()["item"]
    shared = _collect(default, bid, page, SECOND).json()["item"]
    assert len(_items(cid)) == 2
    assert client.delete(f"/api/collections/{default}").status_code == 400    # 默认收藏夹不能删除
    assert client.delete(f"/api/collections/999999").status_code == 404
    assert client.delete(f"/api/collections/{cid}").json() == {"ok": True}
    assert cid not in [c["id"] for c in client.get("/api/collections").json()["collections"]]
    assert client.get(f"/api/collections/{cid}/items").status_code == 404
    # 别的收藏夹还在使用的那条标注保留
    assert shared["mark_id"] in [m["id"] for m in client.get(f"/api/mybooks/{bid}").json()["marks"]]
    assert [i["id"] for i in _items(default)] == [shared["id"]]


def test_items_stay_after_book_deleted(book_dir):
    bid, page = _collection_book(book_dir)
    cid = _new("删书后保留")
    item = _collect(cid, bid, page, SECOND).json()["item"]
    assert _items(cid)[0]["book_exists"] is True
    assert client.delete(f"/api/mybooks/{bid}").json() == {"ok": True}
    kept = _items(cid)
    assert [i["id"] for i in kept] == [item["id"]]
    assert (kept[0]["book_exists"], kept[0]["book_title"], kept[0]["text"]) == (False, "Col Book", SECOND)
    assert client.delete(f"/api/collections/{cid}").status_code == 200


def test_migration_copies_old_excerpts(tmp_path, monkeypatch):
    """升级旧数据库：建两张收藏夹的表，并把原来收藏的句子复制进各自使用者的默认收藏夹。"""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    def upgrade(url, target):
        config = Config(os.path.join(db.session.ROOT, "alembic.ini"))
        config.set_main_option("script_location", os.path.join(db.session.ROOT, "alembic"))
        config.set_main_option("sqlalchemy.url", url)
        command.upgrade(config, target)

    url = "sqlite:///" + str(tmp_path / "old.db")
    monkeypatch.setattr(db.session, "URL", url)                           # 迁移环境从 db.session.URL 取数据库地址
    monkeypatch.setattr(db.migrate, "URL", url)
    upgrade(url, "c3f8d1b6e2a7")                                         # 旧的数据库：只有读书功能的表
    with db.Session(bind=create_engine(url)) as s, s.begin():
        rows = [(1, "excerpt", "Hello", 0), (1, "excerpt", "world", 14), (2, "excerpt", "Second page text", 0),
                (1, "highlight", "Hello", 0)]
        for uid, kind, text, start in rows:
            s.add(db.BookHighlight(user_id=uid, book_id=1, kind=kind, page_no=1, start=start, end=start + len(text),
                                   text=text, book_title="My Book", created_at="2026-12-22T10:00:00+00:00"))
    db.migrate.upgrade_head()

    def check():
        with db.Session(bind=create_engine(url)) as s:
            defaults = s.scalars(select(db.Collection).where(db.Collection.is_default.is_(True))).all()
            assert sorted((c.user_id, c.name) for c in defaults) == [(1, "默认收藏夹"), (2, "默认收藏夹")]
            items = s.scalars(select(db.CollectionItem).order_by(db.CollectionItem.user_id, db.CollectionItem.id)).all()
            assert [(i.user_id, i.kind, i.text, i.mark_id) for i in items] == [(1, "sentence", "Hello", 1), (1, "sentence", "world", 2), (2, "sentence", "Second page text", 3)]
            assert (items[0].sentence, items[0].book_title, items[0].created_at) == ("", "My Book", "2026-12-22T10:00:00+00:00")
            assert items[0].collection_id == next(c.id for c in defaults if c.user_id == 1)

    check()
    db.migrate.upgrade_head()                                            # 再升级一次不会重复复制
    check()


def test_study_word_three_cases(book_dir, monkeypatch):
    data = _make_pdf([[("An unfamiliar zorblax appeared today", 20)]])
    bid = _wait_parsed(_upload(data)["id"])["id"]
    # 从词库里挑一个还没在背词队列里的词
    known = next(w for w in english_buddy.SEED_WORDS if db.user_word(1, db.word_by_head(w[0]).id) is None)
    known_head = known[0]
    deck_ids = lambda: {c["id"] for c in client.get("/api/deck").json()["deck"]}
    before = len(deck_ids())
    # 1. 词库里有的词：直接关联已有编号，不改词库
    known_id = db.word_by_head(known_head).id
    res = client.post("/api/word/study", json={"word": known_head, "book_id": bid, "sentence": "ability"}).json()
    assert (res["word_id"], res["already"], res["created"]) == (known_id, False, False)
    # 2. 词库里没有的词：由模型补全后写入词库，来源 reader
    monkeypatch.setattr(english_buddy, "explain_word", lambda w: {
        "found": True, "head": w, "phonetic": "ˈzɔːrblæks", "pos": "n", "meaning": "测试用的生词"})
    res = client.post("/api/word/study", json={"word": "zorblax", "book_id": bid, "sentence": "A zorblax appeared."}).json()
    assert (res["already"], res["created"]) == (False, True)
    word = db.to_dict(db.word_by_head("zorblax"))
    assert word["source"] == "reader" and word["meaning"] == "测试用的生词"
    assert res["word_id"] in deck_ids() and known_id in deck_ids()
    assert len(deck_ids()) == before + 2                               # 两个词都出现在背词队列里
    # 3. 重复添加：不重复加入队列
    res = client.post("/api/word/study", json={"word": "Zorblax", "book_id": bid}).json()
    assert res["already"] is True
    assert len(deck_ids()) == before + 2
    words = client.get(f"/api/mybooks/{bid}/words").json()["words"]
    assert sorted(w["head"] for w in words) == sorted(["zorblax", known_head])
    assert next(w for w in words if w["head"] == "zorblax")["sentence"] == "A zorblax appeared."
    # 模型不可用时，词库里没有的词加入失败，并且不写入任何数据
    monkeypatch.setattr(english_buddy, "explain_word", _fail_model)
    res = client.post("/api/word/study", json={"word": "qwertyuiop", "book_id": bid})
    assert res.status_code == 503 and db.word_by_head("qwertyuiop") is None
    assert client.delete(f"/api/mybooks/{bid}").status_code == 200


def _fail_model(*args):
    raise llm.ModelError("model unavailable")


def _drop_cap_line(text, x0, size, top, bottom):
    """按字符生成 pdfplumber 风格的一行，用于测试首字母和小型大写字母的处理。"""
    chars, x = [], x0
    for ch in text:
        if not ch.isspace():
            chars.append({"text": ch, "size": size, "x0": x, "x1": x + size * 0.5})
        x += size * (1.1 if ch.isspace() else 0.5)
    return {"text": text, "x0": x0, "x1": x, "top": top, "bottom": bottom, "chars": chars}


def test_clean_lines_merges_drop_cap_with_small_caps():
    """章节开头：大号首字母单独一行，后面的小型大写字母又单独一行，并且排在正文行后面。"""
    lines = [
        _drop_cap_line("I", 72, 27, 249.1, 275.8),
        _drop_cap_line(", as the Vietnam War was heading into its sixteenth year,", 102.3, 14, 258.7, 273.1),
        _drop_cap_line("N 1971", 82.4, 6, 265.5, 271.2),
        _drop_cap_line("Robert Steele from Connecticut made a discovery.", 72, 14, 278.9, 293.3),
        _drop_cap_line("Follow-up research revealed the truth.", 72, 14, 295.4, 309.8),
        _drop_cap_line("It stunned the American public.", 86.4, 14, 318, 332.4),
    ]
    for l in lines:
        if l["chars"] and l["chars"][0]["size"] == 14:
            l["x1"] = 540  # 正文行都排到右边距
    expected = ("In 1971, as the Vietnam War was heading into its sixteenth year, Robert Steele from "
                "Connecticut made a discovery. Follow-up research revealed the truth.\n\n"
                "It stunned the American public.")
    assert english_buddy.clean_lines(lines) == expected


# ---------- 学习图谱 ----------
def _word_id(head):
    with db.Session() as s:
        return s.scalar(select(db.Word.id).where(db.Word.head == head))


def _learn(head):
    """把一个词标成学过的。"""
    wid = _word_id(head)
    db.save_review(1, wid, {"state": "review", "stability": 2, "difficulty": 3, "reps": 1, "lapses": 0},
                   "2026-12-20", "2026-12-16T00:00:00")
    return wid


def _graph_book(book_dir, line):
    """一本一页的书，正文只有一行。返回 (书号, 这一页的文字)。"""
    data = _make_pdf([[(line, 20), ("More words to make this page long enough", 40)]])
    bid = _wait_parsed(_upload(data, "Graph%20Book.pdf")["id"])["id"]
    return bid, client.get(f"/api/mybooks/{bid}/pages?from=1&to=1").json()["pages"][0]["text"]


def _graph():
    body = client.get("/api/study-graph").json()
    return body["nodes"], body["edges"]


def _links(edges, node_id):
    """某个节点连到哪些词：返回 (词节点编号, 关系) 的集合。"""
    return {(e["to"], e["type"]) for e in edges if e["from"] == node_id}


def test_study_graph_empty_without_sentences_and_notes(monkeypatch):
    """没有收藏的句子和笔记时图谱是空的：背过但没有连线的词不单独显示。"""
    monkeypatch.setattr(db, "collected_sentences", lambda user_id: [])
    monkeypatch.setattr(db, "noted_marks", lambda user_id: [])
    assert client.get("/api/study-graph").json() == {"nodes": [], "edges": []}


def test_study_graph_links_sentences_and_notes(book_dir, monkeypatch):
    from sqlalchemy import delete

    _no_model(monkeypatch)
    predict, sensor = _learn("predict"), _learn("sensor")
    unlearned = _word_id("reduce")
    with db.Session() as s, s.begin():                       # 这个词没有背过
        s.execute(delete(db.UserWord).where(db.UserWord.word_id == unlearned))
    bid, page = _graph_book(book_dir, "Sensors PREDICT failure; reduce costs")
    res = _collect(_default()["id"], bid, page, "Sensors PREDICT failure; reduce costs")
    assert res.status_code == 200, res.text
    item = res.json()["item"]
    mark = client.post(f"/api/mybooks/{bid}/marks", json={
        "kind": "highlight", "page_no": 1, "start": 0, "end": 7, "color": "yellow",
        "note": "predicts sensory data", "text": "Sensors"}).json()
    assert client.post(f"/api/mybooks/{bid}/marks", json={
        "kind": "highlight", "page_no": 1, "start": 8, "end": 15, "color": "blue",
        "note": "   ", "text": "PREDICT"}).status_code == 200      # 没有写笔记的标注不是节点
    nodes, edges = _graph()
    by_id = {n["id"]: n for n in nodes}

    sentence_id, note_id = f"s:{item['mark_id']}", f"n:{mark['id']}"
    # 按原形匹配（Sensors、predicts），不区分大小写（PREDICT）
    assert _links(edges, sentence_id) == {("w:%d" % predict, "contains"), ("w:%d" % sensor, "contains")}
    # 只匹配完整的单词：sensory 不算作 sensor
    assert _links(edges, note_id) == {("w:%d" % predict, "mentions")}
    # 没有背过的词不产生节点和连线
    assert "w:%d" % unlearned not in by_id
    assert all(e["to"] != "w:%d" % unlearned for e in edges)
    assert by_id["w:%d" % predict]["jump"] == {"word_id": predict}
    assert by_id["w:%d" % predict]["detail"]                          # 词节点带释义
    assert by_id[sentence_id]["title"] == "Sensors PREDICT failure; reduce costs"
    assert by_id[sentence_id]["book_exists"] is True
    assert by_id[sentence_id]["jump"] == {"book_id": bid, "page_no": 1, "mark_id": item["mark_id"]}
    assert by_id[note_id]["title"] == "predicts sensory data"
    assert by_id[note_id]["detail"] == "Sensors"                       # 笔记所在的标注文字


def test_study_graph_follows_changes(book_dir, monkeypatch):
    _no_model(monkeypatch)
    predict, signal = _learn("predict"), _learn("signal")
    bid, page = _graph_book(book_dir, "predict the signal today.")
    text = "predict the signal today."
    res = _collect(_default()["id"], bid, page, text)
    assert res.status_code == 200, res.text
    first = res.json()["item"]
    res = _collect(_new("图谱二"), bid, page, text)                      # 同一句话收藏到两个收藏夹
    assert res.status_code == 200, res.text
    second = res.json()["item"]
    sentence_id = f"s:{first['mark_id']}"
    mark = client.post(f"/api/mybooks/{bid}/marks", json={
        "kind": "highlight", "page_no": 1, "start": 0, "end": 7, "color": "green",
        "note": "predict", "text": "predict"}).json()
    note_id = f"n:{mark['id']}"
    nodes, edges = _graph()
    assert [n["id"] for n in nodes].count(sentence_id) == 1            # 只有一个句子节点
    assert _links(edges, sentence_id) == {("w:%d" % predict, "contains"), ("w:%d" % signal, "contains")}
    assert _links(edges, note_id) == {("w:%d" % predict, "mentions")}

    client.patch(f"/api/mybooks/{bid}/marks/{mark['id']}", json={"note": "signals matter"})   # 修改笔记
    assert _links(_graph()[1], note_id) == {("w:%d" % signal, "mentions")}
    client.patch(f"/api/mybooks/{bid}/marks/{mark['id']}", json={"note": ""})                  # 清空笔记
    assert f"n:{mark['id']}" not in {n["id"] for n in _graph()[0]}

    assert client.delete(f"/api/collections/items/{first['id']}").status_code == 200          # 删除句子
    assert sentence_id in {n["id"] for n in _graph()[0]}                 # 另一个收藏夹里还有这一句
    assert client.delete(f"/api/collections/items/{second['id']}").status_code == 200
    nodes, edges = _graph()
    assert sentence_id not in {n["id"] for n in nodes}
    assert all(e["from"] != sentence_id for e in edges)


def test_study_graph_keeps_nodes_after_book_deleted(book_dir, monkeypatch):
    _no_model(monkeypatch)
    predict = _learn("predict")
    bid, page = _graph_book(book_dir, "predict the signal today.")
    res = _collect(_default()["id"], bid, page, "predict the signal today.")
    assert res.status_code == 200, res.text
    item = res.json()["item"]
    client.patch(f"/api/mybooks/{bid}/marks/{item['mark_id']}", json={"note": "predict"})    # 在虚线标注上写笔记
    client.delete(f"/api/mybooks/{bid}")
    nodes, edges = _graph()
    by_id = {n["id"]: n for n in nodes}
    for node_id in (f"s:{item['mark_id']}", f"n:{item['mark_id']}"):
        assert by_id[node_id]["book_exists"] is False
    assert _links(edges, f"n:{item['mark_id']}") == {("w:%d" % predict, "mentions")}


def test_vocab_locate():
    wid = _word_id("sensor")
    res = client.get(f"/api/vocab/locate/{wid}")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["exam"] == "cet6"                                     # 按 cet4、cet6、kaoyan……的顺序取第一个
    assert body["word"]["head"] == "sensor" and "state" in body["word"]
    # 位置和词库分页的排序一致：从 offset 开始的第一页第一个词就是它
    page = client.get(f"/api/books/{body['exam']}/words?offset={body['offset']}&limit=1").json()
    assert page["words"][0]["id"] == wid
    assert client.get("/api/vocab/locate/999999").status_code == 404


# ---------- 知识图谱：全部单词 ----------
def test_vocab_graph_marks_learned_words():
    wid = _learn("sensor")
    body = client.get("/api/vocab/graph").json()
    words = {w["id"]: w for w in body["words"]}
    assert [b["id"] for b in body["books"]] == ["cet4", "cet6", "kaoyan", "ielts", "toefl", "other"]
    assert words[wid]["head"] == "sensor" and words[wid]["learned"] is True
    assert "cet6" in words[wid]["books"] and "meaning" in words[wid]
    assert any(not w["learned"] for w in words.values())


# ---------- 知识图谱：词根词缀关系 ----------
def _ingest_roots(morphynet_rows, categories):
    """用临时的 MorphyNet 文件和 Wiktionary 抓取文件导入关系；返回导入结果。"""
    mpath = os.path.join(TMP_DIR, "morphynet.tsv")
    wpath = os.path.join(TMP_DIR, "wiktionary.json")
    with open(mpath, "w", encoding="utf-8") as f:
        f.write("\n".join(morphynet_rows) + "\n")
    with open(wpath, "w", encoding="utf-8") as f:
        json.dump({"source": "Wiktionary", "categories": categories}, f)
    return english_buddy.ingest_roots(mpath, wpath)


MORPHYNET_ROWS = [
    "maintain\tmaintenance\tV\tN\tance\tsuffix",   # 基词和派生词都在词库里
    "sense\tsensor\tN\tN\tor\tsuffix",             # 基词不在词库里
    "sensor\tsensors\tN\tN\ts\tsuffix",            # 屈折变化，跳过
    "moon\tmonth\tN\tN\tth\tsuffix",               # 派生词不在词库里
]
WIKTIONARY_CATS = {
    "signal": ["English terms prefixed with sen-", "English lemmas"],
    "sensor": ["English terms prefixed with sen-", "English terms suffixed with -or (agent noun)"],
    "predict": ["English terms derived from the Proto-Indo-European root *deyḱ-"],
    "reduce": ["English terms derived from the Proto-Indo-European root *deyḱ-", "English verbs"],
}


def test_ingest_roots_skips_inflection_and_repeats_identically():
    first = _ingest_roots(MORPHYNET_ROWS, WIKTIONARY_CATS)
    before = db.word_relations(_word_id("maintenance"), 1)
    second = _ingest_roots(MORPHYNET_ROWS, WIKTIONARY_CATS)
    assert first["rows"] == second["rows"] == 7
    assert first["skipped_inflection"] == 1
    assert db.word_relations(_word_id("maintenance"), 1) == before
    # maintenance 由 maintain 派生，记下基词的词号；sensor 的基词 sense 不在词库里，base_word_id 为空
    assert {"kind": "derive", "name": "ance", "base_word_id": _word_id("maintain")} in before["own"]
    sensor = db.word_relations(_word_id("sensor"), 1)["own"]
    assert {"kind": "derive", "name": "or", "base_word_id": None} in sensor
    assert {"kind": "prefix", "name": "sen-", "base_word_id": None} in sensor
    assert {"kind": "suffix", "name": "-or (agent noun)", "base_word_id": None} in sensor
    # 不是构词分类的分类名不导入；sensors、month 不在词库里，也不导入
    assert not any(r["name"] in ("s", "th") for r in db.word_relations(_word_id("sensor"), 1)["own"])
    with db.Session() as s:
        assert s.scalar(select(db.WordRelation.id).where(db.WordRelation.name == "th")) is None


def test_vocab_relations_lists_links_and_info():
    _ingest_roots(MORPHYNET_ROWS, WIKTIONARY_CATS)
    sensor = _learn("sensor")
    body = client.get(f"/api/vocab/relations?word_id={_word_id('maintenance')}").json()
    assert body["word"] == {"id": _word_id("maintenance"), "head": "maintenance"}
    assert body["info"]["derive"] == [{"name": "ance", "base": {"id": _word_id("maintain"), "head": "maintain"}}]
    # 是否学过和其他测试里的操作保持一致：有学习记录且状态不是 new 才算学过
    maintain = db.user_word(1, _word_id("maintain"))
    assert body["links"]["derive"] == [{"id": _word_id("maintain"), "head": "maintain", "via": "ance",
                                        "learned": bool(maintain) and maintain["state"] != "new"}]
    assert body["more"] == {"derive": 0, "prefix": 0, "root": 0}

    # 基词这一头：maintain 连着由它派生的词
    body = client.get(f"/api/vocab/relations?word_id={_word_id('maintain')}").json()
    assert [l["head"] for l in body["links"]["derive"]] == ["maintenance"]

    # 同前缀、同词源词根：signal 和 sensor 都带 sen-；predict 和 reduce 同属 *deyḱ-
    body = client.get(f"/api/vocab/relations?word_id={_word_id('signal')}").json()
    assert body["info"]["prefix"] == ["sen-"]
    assert body["links"]["prefix"] == [{"id": sensor, "head": "sensor", "via": "sen-", "learned": True}]
    body = client.get(f"/api/vocab/relations?word_id={_word_id('predict')}").json()
    assert body["info"]["root"] == ["*deyḱ-"]
    assert [l["head"] for l in body["links"]["root"]] == ["reduce"]
    # 后缀只在详情里列出，不连线
    body = client.get(f"/api/vocab/relations?word_id={sensor}").json()
    assert body["info"]["suffix"] == ["-or (agent noun)"] and body["links"].get("suffix") is None


def test_vocab_relations_word_without_relations_and_unknown_word():
    _ingest_roots(MORPHYNET_ROWS, WIKTIONARY_CATS)
    body = client.get(f"/api/vocab/relations?word_id={_word_id('budget')}").json()
    assert body["info"] == {"derive": [], "prefix": [], "suffix": [], "root": []}
    assert all(body["links"][k] == [] for k in body["links"])
    assert client.get("/api/vocab/relations?word_id=999999").status_code == 404


def test_vocab_relations_limits_each_kind_to_30():
    words = client.get("/api/vocab/graph").json()["words"]
    first, others = words[0], words[1:]
    rows = [{"word_id": first["id"], "kind": "prefix", "name": "re-", "base_word_id": None}]
    rows += [{"word_id": w["id"], "kind": "prefix", "name": "re-", "base_word_id": None} for w in others]
    db.replace_word_relations(rows)
    body = client.get(f"/api/vocab/relations?word_id={first['id']}").json()
    assert len(body["links"]["prefix"]) == 30
    assert body["more"]["prefix"] == len(others) - 30
    _ingest_roots(MORPHYNET_ROWS, WIKTIONARY_CATS)
