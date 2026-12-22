"""接口层测试：用 FastAPI 自带的测试客户端请求各路由。

测试库是临时目录里的 SQLite 文件，不使用 app/english_buddy.db。
必须在导入 api 之前设置环境变量，所以这几行写在导入之前。
"""

import csv
import os
import re
import sys
import tempfile

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)
TMP_DIR = tempfile.mkdtemp(prefix="english_buddy_test_")
os.environ["ENGLISH_BUDDY_DB_URL"] = "sqlite:///" + os.path.join(TMP_DIR, "test.db")

from fastapi.testclient import TestClient                                     # noqa: E402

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
