#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
English Buddy —— 英语学习产品 Baseline（无 AI 依赖）

包含四条主链：
  1) 词表：按考试（CET4/CET6/考研/雅思/托福）分库，可从开源词库导入
  2) 背单词：FSRS 间隔重复调度（简化实现，线上建议换 py-fsrs）
  3) 阅读推荐：按「近 N 天所学词的覆盖率 + 行业兴趣 + 生词率」给文章打分
  4) 读后练习：完形填空 / 细节判断 / 词义匹配 / 口语题（规则生成）

运行（在 app/ 目录下）：
  python3 english_buddy.py                 # 启动，浏览器打开 http://127.0.0.1:8777（原型页面 + /api 接口）
  python3 english_buddy.py ingest ecdict.csv [版本说明]   # 导入 ECDICT 的考试词
  python3 english_buddy.py fetch           # 只抓一次文章（RSS）
  python3 english_buddy.py relayout <书号>  # 给已上传的书补上段落类型和图（页面文字不变）
  python3 english_buddy.py fetch-roots ../data/wiktionary-roots.json        # 抓取 Wiktionary 的构词分类（需要联网）
  python3 english_buddy.py ingest-roots <morphynet.tsv> <wiktionary.json>   # 导入词根词缀关系

依赖：Python 3.11+，FastAPI，uvicorn，SQLAlchemy 2.x。数据库操作统一放在 db/ 目录，
HTTP 接口在 api.py。
"""

import csv
import hashlib
import io
import json
import os
import random
import re
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

import pdfplumber
import pypdf

import db
import llm

PORT = 8777

EXAMS = ["cet4", "cet6", "kaoyan", "ielts", "toefl"]
EXAM_BOOKS = [
    ("cet4", "四级", "CET-4"),
    ("cet6", "六级", "CET-6"),
    ("kaoyan", "考研", "考研"),
    ("ielts", "雅思", "IELTS"),
    ("toefl", "托福", "TOEFL"),
]
# ECDICT 的 tag。考研在文件里通常写成 ky，这里同时接受项目内的名字。
RAW_TAG_TO_EXAM = {
    "cet4": "cet4",
    "cet6": "cet6",
    "ky": "kaoyan",
    "kaoyan": "kaoyan",
    "ielts": "ielts",
    "toefl": "toefl",
}
HEAD_RE = re.compile(r"^[A-Za-z][A-Za-z'\- ]*$")

# --------------------------------------------------------------------------
# 1. 词表种子数据（head, 音标, 中文释义, 词性, 词频名次(越小越常用), exchange, 适用考试)
#    真实使用时用 `ingest` 导入 ECDICT 的考试词。
# --------------------------------------------------------------------------
SEED_WORDS = [
    ("maintain", "/meɪnˈteɪn/", "维护；维持", "v", 1800, "3:maintains/d:maintained/i:maintaining", "cet4 cet6 kaoyan"),
    ("maintenance", "/ˈmeɪntənəns/", "维护；保养", "n", 2600, "", "cet4 cet6 kaoyan ielts"),
    ("equipment", "/ɪˈkwɪpmənt/", "设备，装备", "n", 1500, "", "cet4 cet6 kaoyan ielts toefl"),
    ("sensor", "/ˈsensə/", "传感器", "n", 5200, "s:sensors", "cet6 kaoyan ielts toefl"),
    ("failure", "/ˈfeɪljə/", "故障；失败", "n", 1700, "s:failures", "cet4 cet6 kaoyan"),
    ("predict", "/prɪˈdɪkt/", "预测", "v", 2100, "d:predicted/i:predicting/3:predicts", "cet4 cet6 kaoyan ielts toefl"),
    ("reduce", "/rɪˈdjuːs/", "减少，降低", "v", 1100, "d:reduced/i:reducing/3:reduces", "cet4 cet6 kaoyan"),
    ("efficiency", "/ɪˈfɪʃənsi/", "效率", "n", 2400, "", "cet4 cet6 kaoyan ielts"),
    ("factory", "/ˈfæktəri/", "工厂", "n", 1900, "s:factories", "cet4 cet6"),
    ("engineer", "/ˌendʒɪˈnɪə/", "工程师", "n", 1600, "s:engineers", "cet4 cet6 kaoyan"),
    ("accurate", "/ˈækjərət/", "准确的", "adj", 2200, "", "cet4 cet6 kaoyan ielts"),
    ("detect", "/dɪˈtekt/", "检测，发现", "v", 2800, "d:detected/i:detecting/3:detects", "cet6 kaoyan ielts toefl"),
    ("signal", "/ˈsɪɡnəl/", "信号", "n", 1400, "s:signals", "cet4 cet6 kaoyan ielts"),
    ("improve", "/ɪmˈpruːv/", "改善，提高", "v", 900, "d:improved/i:improving/3:improves", "cet4 cet6 kaoyan"),
    ("budget", "/ˈbʌdʒɪt/", "预算", "n", 2300, "s:budgets", "cet4 cet6 kaoyan ielts"),
    ("process", "/ˈprəʊses/", "过程；处理", "n", 700, "s:processes/d:processed/i:processing", "cet4 cet6 kaoyan"),
    ("critical", "/ˈkrɪtɪkl/", "关键的；批判的", "adj", 1300, "", "cet4 cet6 kaoyan ielts toefl"),
    ("automate", "/ˈɔːtəmeɪt/", "使自动化", "v", 6800, "d:automated/i:automating/3:automates", "cet6 kaoyan ielts toefl"),
    ("inspection", "/ɪnˈspekʃn/", "检查，巡检", "n", 3400, "s:inspections", "cet6 kaoyan ielts"),
    ("malfunction", "/ˌmælˈfʌŋkʃn/", "故障，失灵", "n", 7200, "s:malfunctions", "kaoyan ielts toefl"),
    ("manufacture", "/ˌmænjuˈfæktʃə/", "制造", "v", 3100, "d:manufactured/i:manufacturing/3:manufactures", "cet6 kaoyan ielts"),
    ("reliable", "/rɪˈlaɪəbl/", "可靠的", "adj", 2500, "", "cet4 cet6 kaoyan ielts"),
    ("invest", "/ɪnˈvest/", "投资", "v", 1200, "d:invested/i:investing/3:invests", "cet4 cet6 kaoyan"),
    ("return", "/rɪˈtɜːn/", "回报；返回", "n", 500, "s:returns/d:returned/i:returning", "cet4 cet6"),
    ("recover", "/rɪˈkʌvə/", "恢复，回收", "v", 2000, "d:recovered/i:recovering/3:recovers", "cet4 cet6 kaoyan"),
    ("evidence", "/ˈevɪdəns/", "证据", "n", 1000, "", "cet4 cet6 kaoyan ielts toefl"),
    ("significant", "/sɪɡˈnɪfɪkənt/", "显著的；重要的", "adj", 800, "", "cet4 cet6 kaoyan ielts toefl"),
    ("memory", "/ˈmeməri/", "记忆；内存", "n", 600, "s:memories", "cet4 cet6 kaoyan"),
    ("consolidate", "/kənˈsɒlɪdeɪt/", "巩固；整合", "v", 5600, "d:consolidated/i:consolidating/3:consolidates", "kaoyan ielts toefl"),
    ("retain", "/rɪˈteɪn/", "保留，记住", "v", 2700, "d:retained/i:retaining/3:retains", "cet6 kaoyan ielts toefl"),
    ("participant", "/pɑːˈtɪsɪpənt/", "参与者", "n", 3300, "s:participants", "cet6 kaoyan ielts"),
    ("experiment", "/ɪkˈsperɪmənt/", "实验", "n", 1000, "s:experiments", "cet4 cet6 kaoyan ielts"),
    ("expose", "/ɪkˈspəʊz/", "暴露，接触", "v", 2900, "d:exposed/i:exposing/3:exposes", "cet6 kaoyan ielts toefl"),
    ("decline", "/dɪˈklaɪn/", "下降；衰退", "v", 1600, "d:declined/i:declining/3:declines", "cet4 cet6 kaoyan ielts"),
    ("benefit", "/ˈbenɪfɪt/", "益处；受益", "n", 950, "s:benefits/d:benefited/i:benefiting", "cet4 cet6 kaoyan"),
    ("routine", "/ruːˈtiːn/", "常规，惯例", "n", 2100, "s:routines", "cet4 cet6 kaoyan ielts"),
    ("adjust", "/əˈdʒʌst/", "调整", "v", 2400, "d:adjusted/i:adjusting/3:adjusts", "cet4 cet6 kaoyan ielts"),
    ("environment", "/ɪnˈvaɪrənmənt/", "环境", "n", 750, "s:environments", "cet4 cet6 kaoyan ielts toefl"),
    ("sustainable", "/səˈsteɪnəbl/", "可持续的", "adj", 3000, "", "cet6 kaoyan ielts toefl"),
    ("emission", "/ɪˈmɪʃn/", "排放", "n", 3800, "s:emissions", "kaoyan ielts toefl"),
    ("transition", "/trænˈzɪʃn/", "转型，过渡", "n", 2600, "s:transitions", "cet6 kaoyan ielts"),
    ("policy", "/ˈpɒləsi/", "政策", "n", 650, "s:policies", "cet4 cet6 kaoyan ielts"),
    ("incentive", "/ɪnˈsentɪv/", "激励，动机", "n", 3500, "s:incentives", "kaoyan ielts toefl"),
    ("consumer", "/kənˈsjuːmə/", "消费者", "n", 1250, "s:consumers", "cet4 cet6 kaoyan"),
    ("adopt", "/əˈdɒpt/", "采用，采纳", "v", 1700, "d:adopted/i:adopting/3:adopts", "cet6 kaoyan ielts"),
    ("resource", "/rɪˈsɔːs/", "资源", "n", 1050, "s:resources", "cet4 cet6 kaoyan"),
    ("artificial", "/ˌɑːtɪˈfɪʃl/", "人工的", "adj", 2900, "", "cet4 cet6 kaoyan ielts toefl"),
    ("evaluate", "/ɪˈvæljueɪt/", "评估", "v", 3200, "d:evaluated/i:evaluating/3:evaluates", "cet6 kaoyan ielts toefl"),
    ("transparent", "/trænsˈpærənt/", "透明的", "adj", 3600, "", "cet6 kaoyan ielts"),
    ("collaboration", "/kəˌlæbəˈreɪʃn/", "协作", "n", 4000, "s:collaborations", "kaoyan ielts toefl"),
    ("strategy", "/ˈstrætədʒi/", "策略", "n", 1100, "s:strategies", "cet4 cet6 kaoyan ielts"),
    ("investigation", "/ɪnˌvestɪˈɡeɪʃn/", "调查", "n", 2800, "s:investigations", "cet6 kaoyan ielts"),
    ("exhibit", "/ɪɡˈzɪbɪt/", "表现出；展品", "v", 3400, "d:exhibited/i:exhibiting/3:exhibits", "kaoyan ielts"),
    ("constraint", "/kənˈstreɪnt/", "限制，约束", "n", 4800, "s:constraints", "kaoyan ielts toefl"),
    ("innovation", "/ˌɪnəˈveɪʃn/", "创新", "n", 2000, "s:innovations", "cet6 kaoyan ielts"),
    ("workforce", "/ˈwɜːkfɔːs/", "劳动力", "n", 3900, "", "cet6 kaoyan ielts toefl"),
    ("remotely", "/rɪˈməʊtli/", "远程地", "adv", 4400, "", "kaoyan ielts"),
    ("productivity", "/ˌprɒdʌkˈtɪvəti/", "生产率", "n", 3100, "", "cet6 kaoyan ielts"),
    ("isolate", "/ˈaɪsəleɪt/", "隔离，孤立", "v", 2900, "d:isolated/i:isolating/3:isolates", "kaoyan ielts toefl"),
    ("colleague", "/ˈkɒliːɡ/", "同事", "n", 2300, "s:colleagues", "cet4 cet6 kaoyan"),
    ("hybrid", "/ˈhaɪbrɪd/", "混合的", "adj", 4600, "", "kaoyan ielts toefl"),
]

SEED_ARTICLES = [
    {
        "title": "How Predictive Maintenance Cuts Factory Costs",
        "source": "seed",
        "category": "manufacturing",
        "url": "seed://predictive-maintenance",
        "text": """Factories have long relied on scheduled maintenance: engineers open equipment after a fixed number of hours, whether or not anything is wrong. This routine keeps machines reliable, but it also wastes money, because healthy parts are replaced and production stops for no reason.

A growing number of plants now use a different strategy. Sensors attached to critical equipment detect small changes in temperature and vibration. A model then evaluates those signals and predicts when a failure is likely to happen. Teams only open the machine when the evidence of trouble is strong.

The benefit is significant. In several pilot projects, unplanned downtime declined by around thirty percent, and maintenance budgets fell as well. The transition is not always easy: a factory needs clean data, a stable network, and engineers willing to adjust old habits.

The most successful teams start small. They pick one production line, expose it to the system for a few months, and improve the model with every malfunction it catches.""",
    },
    {
        "title": "Why Sleep Is Part of the Learning Process",
        "source": "seed",
        "category": "health",
        "url": "seed://sleep-and-memory",
        "text": """Students often treat sleep as time taken away from study. Research on memory suggests the opposite. During deep sleep the brain consolidates what you learned during the day, moving fragile traces into longer-term storage.

In one experiment, participants learned a list of words and were then either allowed to sleep or kept awake. Those who slept retained far more of the list a week later. The effect was significant even when total study time was identical.

The finding has a practical implication. Cramming the night before an exam may feel productive, but it reduces the chance that the material stays in memory. Short, repeated sessions with adequate sleep produce better results.

Teachers and designers of learning products can use this evidence. Spacing review across days, and reminding learners to sleep, is not a soft suggestion; it is part of how memory works. A routine that ignores sleep will always exhibit a decline in retention.""",
    },
    {
        "title": "The Quiet Shift to Hybrid Work",
        "source": "seed",
        "category": "business",
        "url": "seed://hybrid-work",
        "text": """When offices reopened, many companies adopted a hybrid model: two or three days at home, the rest in the office. The policy looked simple, but it changed how teams collaborate.

Supporters point to productivity. Employees who work remotely avoid long commutes and report fewer interruptions. Managers who were sceptical found that output on clear, individual tasks did not decline.

The constraint appears in coordination. New colleagues isolate quickly when they never meet anyone in person, and informal learning disappears. Several firms now invest in structured onboarding days and in tools that make knowledge transparent across teams.

The lesson for leaders is that hybrid work is not a benefit you grant; it is a design problem. Companies that evaluate their own data, rather than copying a competitor, tend to find a balance that keeps both productivity and collaboration.""",
    },
]

FEEDS = [
    ("https://feeds.bbci.co.uk/news/business/rss.xml", "business"),
    ("https://feeds.bbci.co.uk/news/technology/rss.xml", "technology"),
    ("https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "science"),
    ("https://www.theguardian.com/world/rss", "world"),
    ("https://feeds.arstechnica.com/arstechnica/index", "technology"),
    ("https://www.sciencedaily.com/rss/top/science.xml", "science"),
]

INDUSTRIES = {
    "manufacturing": ["automobile", "machinery", "energy", "logistics"],
    "technology": ["software", "ai", "internet", "chips"],
    "finance": ["banking", "investment", "insurance"],
    "healthcare": ["medicine", "nursing", "pharma"],
    "education": ["teaching", "training", "edtech"],
    "energy": ["oil", "power", "renewable"],
    "media": ["journalism", "content", "video"],
    "public": ["government", "policy", "state-owned"],
}


# --------------------------------------------------------------------------
# 2. 数据库（表结构和查询都在 db/ 目录，这里只负责初始化）
# --------------------------------------------------------------------------
def init_db():
    db.init_db(SEED_WORDS, SEED_ARTICLES)


# --------------------------------------------------------------------------
# 3. 词形归一（lemma）
# --------------------------------------------------------------------------
_TOKEN = re.compile(r"[A-Za-z][A-Za-z'\-]*")
_STOP = set("""a an the and or but if while of to in on at for with from by as is are was were be been being
this that these those it its he she they them his her their you your i we us our not no do does did have has had
will would can could may might must should there here what which who whom when where why how than then so such
about into over under between during before after above below up down out off again more most very much many
also just only even still however therefore thus because both either neither each other some any all""".split())


def tokenize(text):
    return [t.lower() for t in _TOKEN.findall(text or "")]


def normalise_form(tok):
    tok = tok.strip("'-").lower()
    return tok


class Lemmatizer:
    """用词库里的 head + exchange 建表，查不到再走后缀规则。"""

    def __init__(self, forms):
        """forms 是 (head, exchange) 的列表，由 db.word_forms() 提供。"""
        self.heads = set()
        self.form2head = {}
        for head, exchange in forms:
            h = head.strip().lower()
            self.heads.add(h)
            self.form2head[h] = h
            ex = exchange or ""
            for part in ex.split("/"):
                if ":" in part:
                    _, form = part.split(":", 1)
                    for f in form.split(","):
                        f = f.strip().lower()
                        if f:
                            self.form2head.setdefault(f, h)

    def lemma(self, tok):
        tok = normalise_form(tok)
        if not tok:
            return tok
        if tok in self.form2head:
            return self.form2head[tok]
        for suf, rep in (
            ("ies", "y"), ("es", ""), ("s", ""), ("ed", ""), ("ed", "e"),
            ("ing", ""), ("ing", "e"), ("ly", ""), ("er", ""), ("est", ""),
        ):
            if tok.endswith(suf) and len(tok) - len(suf) >= 3:
                cand = tok[: -len(suf)] + rep
                if cand in self.heads:
                    return cand
        return tok


# --------------------------------------------------------------------------
# 4. FSRS 简化实现（生产建议直接换 py-fsrs，接口一致）
# --------------------------------------------------------------------------
W = [0.212, 1.2931, 2.3065, 8.2956, 6.4133, 0.8334, 3.0194, 0.001,
     1.8722, 0.1666, 0.796, 1.4835, 0.0614, 0.2629, 1.6483]
DECAY = -0.5
FACTOR = 19.0 / 81.0
RETENTION = 0.9


def _interval(stability):
    ivl = (stability / FACTOR) * (RETENTION ** (1 / DECAY) - 1)
    return max(1, round(ivl))


def review_card(card, rating):
    """card: dict(state, stability, difficulty, reps, lapses); rating: 1..4"""
    s = card["stability"] or 0.0
    d = card["difficulty"] or 0.0
    reps = card["reps"] or 0
    lapses = card["lapses"] or 0
    state = card.get("state") or "new"

    if state == "new" or s <= 0:
        s = W[min(rating, 4) - 1]
        d = W[4] - (rating - 3) * W[5]
        d = min(10.0, max(1.0, d))
        state = "review"
        reps += 1
        return {"state": state, "stability": s, "difficulty": d,
                "reps": reps, "lapses": lapses, "interval": _interval(s)}

    elapsed = 1.0
    if card.get("last_review"):
        try:
            last = datetime.fromisoformat(card["last_review"])
            elapsed = max(0.5, (datetime.now() - last).total_seconds() / 86400)
        except Exception:
            elapsed = 1.0
    r = (1 + FACTOR * elapsed / s) ** DECAY

    if rating == 1:  # Again
        s = W[11] * (d ** -W[12]) * (((s + 1) ** W[13]) - 1) * pow(2.718281828, W[14] * (1 - r))
        s = max(0.1, s)
        lapses += 1
        state = "relearning"
    else:
        hard = 1.0 if rating != 2 else 0.6
        easy = 1.0 if rating != 4 else 1.3
        inc = (pow(2.718281828, W[8]) * (11 - d) * (s ** -W[9])
               * (pow(2.718281828, W[10] * (1 - r)) - 1) * hard * easy)
        s = s * (1 + inc)
        state = "review"
    d = min(10.0, max(1.0, d - W[6] * (rating - 3)))
    reps += 1
    return {"state": state, "stability": s, "difficulty": d,
            "reps": reps, "lapses": lapses, "interval": _interval(s)}


# --------------------------------------------------------------------------
# 5. 文章抓取（RSS + 正文提取）
# --------------------------------------------------------------------------
class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "header", "aside", "form", "noscript"}

    def __init__(self):
        super().__init__()
        self.skip = 0
        self.chunks = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            t = data.strip()
            if t:
                self.chunks.append(t)


def html_to_text(html):
    p = _TextExtractor()
    try:
        p.feed(html)
    except Exception:
        pass
    chunks = [c for c in p.chunks if len(c) > 30]
    text = "\n".join(chunks)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def http_get(url, timeout=6):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; EnglishBuddy/0.1)",
        "Accept": "application/rss+xml,text/html,*/*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    for enc in ("utf-8", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")


def parse_rss(xml):
    items = []
    for block in re.findall(r"<item[\s>].*?</item>", xml, re.S)[:12]:
        def pick(tag):
            m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", block, re.S)
            return re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else ""
        link = pick("link")
        if link:
            items.append({"title": pick("title"), "link": link,
                          "pub": pick("pubDate"), "desc": pick("description")})
    return items


def fetch_articles(limit_per_feed=3):
    added = 0
    for url, cat in FEEDS:
        try:
            xml = http_get(url)
        except Exception as e:
            print(f"[feed] {url} 失败: {e}")
            continue
        for item in parse_rss(xml)[:limit_per_feed]:
            if db.article_by_url(item["link"]) is not None:
                continue
            try:
                page = http_get(item["link"])
                text = html_to_text(page)
            except Exception:
                text = item["desc"]
            if len(text.split()) < 120:
                continue
            ok = db.add_article(
                url=item["link"], title=item["title"][:200],
                source=urllib.parse.urlparse(url).netloc, category=cat,
                published=item["pub"][:40] or date.today().isoformat(), content=text,
                wordcount=len(text.split()), fetched_at=datetime.now().isoformat(timespec="seconds"),
            )
            added += 1 if ok else 0
        time.sleep(0.4)
    return added


FETCH = {"running": False, "added": 0, "error": ""}


def _bg_fetch():
    FETCH["running"] = True
    FETCH["error"] = ""
    try:
        FETCH["added"] = fetch_articles()
    except Exception as e:
        FETCH["error"] = str(e)
    finally:
        FETCH["running"] = False


def start_bg_fetch():
    if FETCH["running"]:
        return False
    threading.Thread(target=_bg_fetch, daemon=True).start()
    return True


def ensure_articles(minimum=6):
    """文章不足时后台补抓，绝不阻塞服务启动（无网络也能用种子文章）。"""
    if db.count_articles() < minimum:
        start_bg_fetch()


# --------------------------------------------------------------------------
# 6. 推荐：覆盖率 + 兴趣 + 生词率
# --------------------------------------------------------------------------
def recent_learned(user_id, days=7):
    since = (datetime.now() - timedelta(days=days)).isoformat()
    return {r["head"].lower(): r for r in db.recent_learned(user_id, since)}


def known_words(user_id):
    return db.known_heads(user_id)


EXAM_ORDER = ["cet4", "cet6", "kaoyan", "ielts", "toefl"]
BELOW = {"cet4": [], "cet6": ["cet4"], "kaoyan": ["cet4", "cet6"],
         "ielts": ["cet4", "cet6"], "toefl": ["cet4", "cet6"]}


def assumed_known(exam):
    """把目标考试以下级别的词视为已掌握——没有这个假设，生词率会算成 90%+，失去 i+1 的意义。"""
    return db.heads_tagged(BELOW.get(exam, []))


def score_article(article, target_words, known, interests, lem, today=date.today()):
    text = article.content or ""
    toks = [t for t in tokenize(text) if t not in _STOP]
    lemmas = [lem.lemma(t) for t in toks]
    total = max(1, len(lemmas))

    hit = {}
    for raw, l in zip(toks, lemmas):
        if l in target_words:
            hit.setdefault(l, raw)
    coverage = len(hit) / max(1, len(target_words))
    hit_count = len(hit)

    unknown = sum(1 for l in lemmas if l not in known)
    unknown_ratio = unknown / total
    reliable = len(known) >= 200

    # i+1：生词率落在 4%~12% 最合适（太低无聊，太高挫败）
    if not reliable:
        diff = 0.65
    elif 0.04 <= unknown_ratio <= 0.12:
        diff = 1.0
    else:
        diff = max(0.0, 1.0 - abs(unknown_ratio - 0.08) / 0.16)

    wc = article.wordcount or total
    length = 1.0 if 180 <= wc <= 600 else max(0.2, 1.0 - abs(wc - 380) / 1200)

    cat = (article.category or "").lower()
    interest_set = {i.strip().lower() for i in (interests or "").split(",") if i.strip()}
    interest = 1.0 if cat in interest_set else 0.0
    kw_hits = sum(1 for i in interest_set if len(i) > 3 and i in text.lower())
    interest = min(1.0, interest + 0.25 * kw_hits)

    score = 3.2 * coverage + 1.6 * interest + 1.2 * diff + 0.6 * length
    reasons = []
    if hit_count:
        reasons.append(f"覆盖近期 {hit_count} 个词：{', '.join(list(hit.values())[:6])}")
    if interest >= 0.9:
        reasons.append(f"匹配兴趣：{article.category}")
    reasons.append(f"生词率 {unknown_ratio * 100:.0f}%" + ("" if reliable else "（词库偏小，仅供参考）"))
    return {"score": round(score, 2), "coverage": round(coverage, 3), "hit_count": hit_count,
            "unknown_ratio": round(unknown_ratio, 3), "hits": list(hit.values())[:8],
            "reasons": reasons}


def recommend(user_id, limit=6):
    user = db.get_user(user_id)
    lem = Lemmatizer(db.word_forms())
    target = recent_learned(user_id)
    known = known_words(user_id) | set(target) | assumed_known(user.exam)
    statuses = {st["article_id"]: st for st in db.article_statuses(user_id)}
    out = []
    for a in db.recent_articles():
        st = statuses.get(a.id)
        if st and st["skipped_at"]:
            continue                      # 用户已略过的文章不再推荐
        s = score_article(a, target, known, user.interests, lem)
        out.append({**db.to_dict(a), **s, "favorite": bool(st and st["favorite"])})
    out.sort(key=lambda x: (not x["favorite"], -x["score"]))   # 已收藏的排最前
    return out[:limit], target


# --------------------------------------------------------------------------
# 7. 读后练习生成（规则版）
# --------------------------------------------------------------------------
def _sentences(text):
    parts = re.split(r"(?<=[.!?])\s+", text.replace("\n", " "))
    return [p.strip() for p in parts if len(p.split()) >= 6]


def build_exercises(user_id, article_id, seed=None):
    rnd = random.Random(seed)
    art = db.article_by_id(article_id)
    if not art:
        return None
    lem = Lemmatizer(db.word_forms())
    target = recent_learned(user_id)
    text = art.content
    sents = _sentences(text)

    # 文中出现的近期词（按原形去重）
    appeared, seen = [], set()
    for s in sents:
        for t in tokenize(s):
            l = lem.lemma(t)
            if l in target and l not in seen:
                seen.add(l)
                appeared.append(l)
    picked = appeared[:6]

    words = {h: db.to_dict(w) for h, w in db.words_by_heads(picked).items()}

    # --- 1) 完形填空：挖掉近期词，干扰项同词性且词频接近
    def cloze_item(w, sent):
        opts = db.cloze_distractors(w["pos"], w["id"], w["head"], w["frq"] or 5000)[:3]
        if len(opts) < 3:
            return None
        options = opts + [w["head"]]
        rnd.shuffle(options)
        blanked = re.sub(rf"\b{w['head']}\w*\b", "______", sent, count=1, flags=re.I)
        if blanked == sent:
            return None
        return {"type": "cloze", "word": w["head"], "word_id": w["id"], "meaning": w["meaning"],
                "sentence": blanked, "options": options, "answer": w["head"]}

    cloze, used = [], set()
    for l in picked:
        w = words.get(l)
        if not w:
            continue
        sent = next((s for s in sents if re.search(rf"\b{l}\w*\b", s, re.I)), None)
        if not sent:
            continue
        item = cloze_item(w, sent)
        if item:
            cloze.append(item)
            used.add(l)
        if len(cloze) >= 4:
            break

    # 近期词不够时，用文中出现的高频词兜底（保证每次至少 3 题）
    if len(cloze) < 3:
        for t in tokenize(text):
            if len(cloze) >= 3:
                break
            l = lem.lemma(t)
            if l in used or l in target:
                continue
            row = db.word_by_head(l)
            if not row:
                continue
            sent = next((s for s in sents if re.search(rf"\b{l}\w*\b", s, re.I)), None)
            if not sent:
                continue
            item = cloze_item(db.to_dict(row), sent)
            if item:
                cloze.append(item)
                used.add(l)

    # --- 2) 细节判断：原文句 vs 篡改句
    tf = []
    cands = [s for s in sents if any(re.search(rf"\b{l}\w*\b", s, re.I) for l in picked)]
    rest = [s for s in sents if s not in cands]
    want_false = False
    for s in (cands + rest):
        if len(tf) >= 4:
            break
        if not want_false:
            tf.append({"type": "tf", "statement": s, "answer": True,
                       "hint": "该句与原文一致（TRUE）"})
            want_false = True
        else:
            fake = _mutate(s)
            if fake == s:
                continue
            tf.append({"type": "tf", "statement": fake, "answer": False,
                       "hint": "该句被改动过：数字 / 否定 / 比较关系与原文不符（FALSE）"})
            want_false = False

    # --- 3) 词义匹配：目标词的英文释义 → 选中文
    practice = list(dict.fromkeys(picked + list(used)))
    meaning = []
    for l in practice[:4]:
        w = words.get(l)
        if not w:
            continue
        wrong = db.meanings_like(w["pos"], w["id"])
        if len(wrong) < 3:
            wrong = db.meanings_other_than(w["id"])
        opts = wrong + [w["meaning"]]
        if len(opts) < 4:
            continue
        rnd.shuffle(opts)
        meaning.append({"type": "meaning", "word": w["head"], "word_id": w["id"],
                        "options": opts, "answer": w["meaning"]})

    # --- 4) 口语题：目标词 + 文章话题
    user = db.get_user(user_id)
    topic = art.title
    speaking = [{
        "type": "speaking",
        "prompts": [
            f"用 3 句话总结《{topic}》的核心观点，尽量用上：{', '.join(picked[:3]) or '本文关键词'}。",
            f"你所在的 {user.industry or '行业'} 会受这个话题影响吗？用 4 句话说明，至少用 2 个新词。",
            f"如果让你反驳作者，你会怎么说？先讲立场，再给一个例子（30 秒）。",
        ],
        "target_words": picked,
        "rubric": ["是否用上了目标词", "是否有明确立场", "是否给了具体例子", "停顿是否超过 5 秒"],
    }]

    return {"article": {"id": art.id, "title": art.title, "source": art.source,
                        "category": art.category, "wordcount": art.wordcount},
            "target_words": [{"word": l, "meaning": (words.get(l) or {}).get("meaning", ""),
                              "phonetic": (words.get(l) or {}).get("phonetic", "")} for l in practice],
            "cloze": cloze, "tf": tf, "meaning": meaning, "speaking": speaking}


def _mutate(sentence):
    """把一个事实轻微篡改：数字± / 反义词 / 比较关系 / 否定插入（原文已有否定则不用否定法）。"""
    m = re.search(r"\b(\d+)(\s?percent|\s?%|\s?days?|\s?years?)?\b", sentence)
    if m:
        n = int(m.group(1))
        new = str(max(1, n * 2 if n < 10 else int(n * 1.4)))
        return sentence[:m.start(1)] + new + sentence[m.end(1):]
    for a, b in ((" declined", " increased"), (" increased", " declined"),
                 (" fell", " rose"), (" rose", " fell"),
                 (" reduce", " raise"), (" raises", " reduces"),
                 (" lower", " higher"), (" higher", " lower"),
                 (" better", " worse"), (" worse", " better"),
                 (" more ", " fewer "), (" fewer ", " more "),
                 (" decline", " rise"), (" improved", " worsened")):
        if a in sentence:
            return sentence.replace(a, b, 1)
    if re.search(r"\b(not|n't|either)\b", sentence):
        return sentence
    for aux in (r"\b(does|do|did|can|will|has|have|had)\b", r"\b(is|are|was|were)\b"):
        m = re.search(aux, sentence)
        if m:
            return sentence[:m.end()] + " not" + sentence[m.end():]
    return sentence


# --------------------------------------------------------------------------
# 8. 词库导入
# --------------------------------------------------------------------------
def _blank(value):
    return (value or "").strip()


def ingest_file(path, source_version=""):
    """导入 ECDICT 的 CSV。考试标签来自 tag 字段，已有词头会被合并。"""
    if not os.path.exists(path):
        print("文件不存在:", path)
        return None
    if os.path.splitext(path)[1].lower() != ".csv":
        print("只接受 ECDICT 的 csv 文件，不导入 json 或 txt。")
        return None
    version = source_version or os.path.basename(path)
    kept = {}
    skipped_no_exam = skipped_bad_head = 0
    raw_tags = {}
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        for row in csv.DictReader(handle):
            exams = []
            for token in _blank(row.get("tag")).lower().split():
                exam = RAW_TAG_TO_EXAM.get(token)
                if exam and exam not in exams:
                    exams.append(exam)
                    raw_tags[token] = raw_tags.get(token, 0) + 1
            if not exams:
                skipped_no_exam += 1
                continue
            head = _blank(row.get("word")).lower()
            if not head or not HEAD_RE.match(head):
                skipped_bad_head += 1
                continue
            fields = {
                "phonetic": _blank(row.get("phonetic")),
                "meaning": _blank(row.get("translation")),
                "pos": _blank(row.get("pos")),
                "exchange": _blank(row.get("exchange")),
            }
            current = kept.get(head)
            if current is None:
                kept[head] = {"head": head, "exams": exams, "source": "ECDICT",
                              "source_version": version, **fields}
                continue
            for exam in exams:
                if exam not in current["exams"]:
                    current["exams"].append(exam)
            for key, value in fields.items():
                if value and not current[key]:
                    current[key] = value
    result = db.import_exam_words(list(kept.values()))
    counts = db.count_by_exam(EXAMS)
    skipped = skipped_no_exam + skipped_bad_head
    summary = {
        "inserted": result["inserted"],
        "updated": result["updated"],
        "skipped": skipped,
        "skipped_no_exam": skipped_no_exam,
        "skipped_bad_head": skipped_bad_head,
        "counts": counts,
        "raw_tags": raw_tags,
        "source_version": version,
    }
    print(
        f"导入完成：新增 {summary['inserted']}，更新 {summary['updated']}，"
        f"跳过 {skipped}（无考试标签 {skipped_no_exam}，词头不合法 {skipped_bad_head}）"
    )
    print("当前词数：" + " · ".join(f"{exam} {counts[exam]}" for exam in EXAMS))
    if raw_tags:
        print("读到的标签：" + "，".join(f"{tag} {raw_tags[tag]}" for tag in sorted(raw_tags)))
    return summary


def exam_books(user_id=1):
    """五个考试各至多一本词书。没有词的考试留空，页面显示「暂无词书」。"""
    stats = {row["exam"]: row for row in db.exam_book_stats(user_id, EXAMS)}
    exams = []
    for exam, name, short in EXAM_BOOKS:
        stat = stats[exam]
        books = []
        if stat["total"]:
            books.append({
                "id": exam,
                "title": name,
                "short": short,
                "total": stat["total"],
                "learned": stat["learned"],
                "progress": round(stat["learned"] / stat["total"] * 100),
            })
        exams.append({"id": exam, "name": name, "short": short, "books": books})
    return exams


def exam_words(exam, offset=0, limit=40):
    """一个考试的单词页。未知考试返回 None。"""
    if exam not in EXAMS:
        return None
    page = db.words_in_exam(exam, offset, limit)
    for word in page["words"]:
        word["example"] = ""
        word["reviews"] = []
        word["books"] = [exam]
    return page


# --------------------------------------------------------------------------
# 9. 业务接口
# --------------------------------------------------------------------------
def get_state(user_id=1):
    u = db.to_dict(db.get_user(user_id))
    learned = db.count_user_words(user_id)
    due = db.count_due(user_id, date.today().isoformat())
    by_exam = db.count_by_exam(EXAMS)
    arts = db.count_articles()
    return {"user": u, "learned": learned, "due": due, "articles": arts,
            "exams": by_exam, "industries": INDUSTRIES, "today": date.today().isoformat(),
            "gen_ratio": int(db.get_setting(user_id, "gen_ratio", "50")),
            "study_difficulty": db.get_setting(user_id, "study_difficulty", "easy")}


def get_deck(user_id=1, limit=None):
    u = db.get_user(user_id)
    limit = limit or u.daily_new * 3
    deck = db.due_cards(user_id, date.today().isoformat(), limit)
    if len(deck) < limit:
        need = min(limit - len(deck), u.daily_new)
        deck += db.new_words(user_id, u.exam, need)
    return {"deck": deck, "count": len(deck)}


def post_review(user_id, word_id, rating):
    card = db.user_word(user_id, word_id) or {"state": "new", "stability": 0, "difficulty": 0,
                                              "reps": 0, "lapses": 0, "last_review": None}
    res = review_card(card, max(1, min(4, int(rating))))
    due = (datetime.now() + timedelta(days=res["interval"])).date().isoformat()
    db.save_review(user_id, word_id, res, due, datetime.now().isoformat(timespec="seconds"))
    return {"next_due": due, "interval": res["interval"], "stability": round(res["stability"], 2)}


def get_article(article_id, user_id=1):
    a = db.article_by_id(article_id)
    if not a:
        return None
    lem = Lemmatizer(db.word_forms())
    target = recent_learned(user_id)
    hits = []
    for t in tokenize(a.content):
        l = lem.lemma(t)
        if l in target and l not in hits:
            hits.append(l)
    out = db.to_dict(a)
    out["hits"] = hits
    st = next((s for s in db.article_statuses(user_id) if s["article_id"] == article_id), None)
    out["favorite"] = bool(st and st["favorite"])
    return out


# --------------------------------------------------------------------------
# 10. 读后练习的保存与判分、查词、文章收藏与略过、来源比例
# --------------------------------------------------------------------------
GEN_RATIO_RANGE = range(0, 101)
TYPE_TITLES = {"cloze": "选词填空", "tf": "判断正误", "meaning": "词义理解", "speaking": "口语表达"}
# 作答前发给浏览器的提示；不透露答案
TYPE_HINTS = {"cloze": "从选项中选出最适合填入空白处的单词。",
              "tf": "判断这句话是否与原文一致。",
              "meaning": "选出这个词的正确中文释义。",
              "speaking": "按提示口头回答，尽量用上目标词。"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _exercise_payload(raw) -> dict:
    """把 build_exercises 的结果整理成一套带编号的题（含答案，只在数据库里保存）。"""
    exs = []
    for i, it in enumerate(raw["cloze"], 1):
        exs.append({"eid": f"c{i}", "type": "cloze", "word": it["word"], "word_id": it["word_id"],
                    "stem": it["sentence"], "options": list(it["options"]),
                    "answer": it["options"].index(it["answer"]),
                    "explain": f"正确答案是 {it['word']}：{it['meaning']}"})
    for i, it in enumerate(raw["tf"], 1):
        answer = 0 if it["answer"] else 1
        exs.append({"eid": f"t{i}", "type": "tf", "stem": it["statement"],
                    "options": ["正确", "错误"], "answer": answer, "explain": it["hint"]})
    for i, it in enumerate(raw["meaning"], 1):
        exs.append({"eid": f"m{i}", "type": "meaning", "word": it["word"], "word_id": it["word_id"],
                    "stem": f"「{it['word']}」的中文意思是：", "options": list(it["options"]),
                    "answer": it["options"].index(it["answer"]),
                    "explain": f"「{it['word']}」：{it['answer']}"})
    speaking = raw["speaking"][0] if raw["speaking"] else None
    if speaking:
        exs.append({"eid": "s1", "type": "speaking", "stem": "", "options": [],
                    "prompts": speaking["prompts"], "target_words": speaking["target_words"],
                    "rubric": speaking["rubric"]})
    return {"article": raw["article"], "target_words": raw["target_words"], "exercises": exs}


def _public_set(payload) -> dict:
    """发给浏览器的内容：去掉答案，每道题带编号。"""
    items = []
    for it in payload["exercises"]:
        pub = {"eid": it["eid"], "type": it["type"], "title": TYPE_TITLES[it["type"]], "stem": it["stem"]}
        if it["type"] == "speaking":
            pub.update({"prompts": it["prompts"], "target_words": it["target_words"],
                        "rubric": it["rubric"]})
        else:
            pub["options"] = list(it["options"])
            pub["explain"] = TYPE_HINTS[it["type"]]   # 作答前的提示，不透露答案
        items.append(pub)
    return {"article": payload["article"], "target_words": payload["target_words"],
            "exercises": items}


def get_exercise_set(user_id, article_id, new=False):
    """返回用户在这篇文章上已保存的一套题；没有（或要求换新的）时生成并保存。文章不存在返回 None。"""
    if db.article_by_id(article_id) is None:
        return None
    row = None if new else db.latest_exercise_set(user_id, article_id)
    if row is None:
        payload = _exercise_payload(build_exercises(user_id, article_id))
        row = {"id": db.save_exercise_set(user_id, article_id, payload, _now()), "payload": payload}
    return {"set_id": row["id"], **_public_set(row["payload"])}


def grade_exercise(user_id, set_id, eid, choice):
    """按保存的题判分并写入答题记录。题目不存在或不属于该用户时返回 None。"""
    row = db.exercise_set_by_id(set_id)
    if row is None or row["user_id"] != user_id:
        return None
    it = next((x for x in row["payload"]["exercises"] if x["eid"] == eid and x["type"] != "speaking"), None)
    if it is None:
        return None
    try:
        choice = int(choice)
    except (TypeError, ValueError):
        choice = -1
    first = db.answered_choices(user_id, set_id).get(eid)
    repeated = first is not None
    correct = (first if repeated else choice) == it["answer"]
    if not repeated:
        db.add_answer_log(user_id, "exercise", set_id, int(correct), {"eid": eid, "choice": choice}, _now())
    return {"correct": correct, "answer": it["options"][it["answer"]], "answer_index": it["answer"],
            "explain": it["explain"], "word": it.get("word"), "word_id": it.get("word_id"),
            "repeated": repeated}


def request_due_today(word_id):
    """把一个词的到期时间改成今天；单词不存在返回 False。"""
    if db.word_by_id(word_id) is None:
        return False
    db.set_due_today(1, word_id, date.today().isoformat(), _now())
    return True


def _word_pattern(head, exchange) -> str:
    """匹配某个词及其词形的正则。"""
    forms = [head] + [f.strip() for part in (exchange or "").split("/") if ":" in part
                      for f in part.split(":", 1)[1].split(",") if f.strip()]
    alt = "|".join(re.escape(f) for f in dict.fromkeys(forms))
    return r"\b(?:" + alt + r")\b"


def lookup_word(form):
    """按原形查词库，例句取自已保存的文章（最多三句）。词库里没有时 found 为 False。"""
    form = normalise_form(form)[:40]
    lem = Lemmatizer(db.word_forms())
    head = lem.lemma(form)
    row = db.word_by_head(head)
    if row is None:
        return {"found": False, "form": form}
    w = db.to_dict(row)
    pattern = _word_pattern(w["head"], w["exchange"])
    examples = []
    # 用去掉最后一个字母的词干做筛选，这样只出现变形（如 factories）的文章也能找到
    for a in db.articles_with_text(w["head"][:-1] if len(w["head"]) > 3 else w["head"]):
        for s in _sentences(a.content):
            if re.search(pattern, s, re.I) and s.strip() not in examples:
                examples.append(s.strip())
                if len(examples) >= 3:
                    break
        if len(examples) >= 3:
            break
    return {"found": True, "head": w["head"], "phonetic": w["phonetic"], "pos": w["pos"],
            "meaning": w["meaning"], "examples": examples}


# --------------------------------------------------------------------------
# 模型功能：词库里没有的词和选中的文字交给模型处理
# --------------------------------------------------------------------------
_WORD_SHAPE = re.compile(r"[a-z][a-z'\- ]{0,39}")     # 字母、撇号、连字符，可以带空格（短语）
TEXT_ACTIONS = ("translate", "explain", "summarize")
MAX_TEXT_LEN = 2000


def _bad_request():
    return ValueError("bad request")


def _answer_key(text) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _cached(kind, key):
    hit = db.get_model_answer(kind, key)
    return None if hit is None else json.loads(hit["result"])


def _remember(kind, key, text, result) -> dict:
    # 调用模型时没有打开的事务；这里用一个新事务写入答案
    row = db.add_model_answer(kind, key, text, llm.model_name(),
                             json.dumps(result, ensure_ascii=False), datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return json.loads(row["result"])


def explain_word(word):
    """让模型解释一个词库里没有的词。输入不合法时抛出 ValueError；模型不可用时抛出 llm.ModelError。"""
    w = (word or "").strip().lower()
    if not _WORD_SHAPE.fullmatch(w):
        raise _bad_request()
    key = _answer_key(w)
    hit = _cached("word", key)
    if hit is not None:
        return hit
    answer = llm.explain_word(w)                  # 事务外调用模型
    if answer is None:
        result = {"found": False, "form": w}
    else:
        result = {"found": True, **answer, "source": "model"}
    return _remember("word", key, w, result)


def ask_text(action, text):
    """让模型处理一段选中的文字。输入不合法时抛出 ValueError；模型不可用时抛出 llm.ModelError。"""
    if action not in TEXT_ACTIONS:
        raise _bad_request()
    t = (text or "").strip()
    if not t or len(t) > MAX_TEXT_LEN:
        raise _bad_request()
    key = _answer_key(t)
    hit = _cached(action, key)
    if hit is not None:
        return hit
    result = {"ok": True, "action": action, "text": t, "result": llm.handle_text(action, t)}  # 事务外调用模型
    return _remember(action, key, t, result)


def set_favorite(article_id, favorite) -> bool:
    if db.article_by_id(article_id) is None:
        return False
    db.set_article_favorite(1, article_id, bool(favorite))
    return True


def skip_recommendations() -> int:
    """把当前推荐列表里未收藏的文章标记为已略过。"""
    articles, _ = recommend(1)
    return db.skip_articles(1, [a["id"] for a in articles if not a["favorite"]], _now())


def restore_recommendations() -> int:
    """取消全部略过标记，并在后台抓取一次新文章。"""
    count = db.restore_articles(1)
    start_bg_fetch()
    return count


def save_gen_ratio(value) -> None:
    """来源比例是 0 到 100 的整数（百分比）；其他取值按 50 保存。"""
    ratio = int(value) if isinstance(value, int) and not isinstance(value, bool) else 50
    db.set_setting(1, "gen_ratio", ratio if ratio in GEN_RATIO_RANGE else 50)


# 背词难度：难 3 次、中 2 次、易 1 次。换算成次数由页面完成，后端只保存取值
STUDY_DIFFICULTIES = ("hard", "medium", "easy")


def save_study_difficulty(value) -> None:
    """只接受 hard、medium、easy，其他取值抛出异常，不保存。"""
    if value not in STUDY_DIFFICULTIES:
        raise ValueError("invalid study_difficulty")
    db.set_setting(1, "study_difficulty", value)


# --------------------------------------------------------------------------
# 上传的书：解析 PDF、读书、标注、加入背词
# --------------------------------------------------------------------------
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # 仓库根目录
BOOK_DIR = os.path.join(ROOT, "data", "books")                      # 上传的 PDF 保存在这里，不进仓库
MAX_BOOK_BYTES = 50 * 1024 * 1024                                   # 最大 50 MB
BOOK_COLORS = ("yellow", "green", "blue", "red")
MARK_KINDS = ("highlight", "excerpt")
BOOK_LAYOUTS = ("original", "bilingual")            # 原文样式、对照样式
MAX_MARK_TEXT = 2000
MAX_SENTENCE = 500
MAX_PAGE_RANGE = 300
_PAGE_NO = re.compile(r"[\d\s\-–—.]*")            # 只有页码的行
_HAS_TEXT = re.compile(r"[A-Za-z0-9]")
_PARSE_LOCK = threading.Lock()                   # 一次只解析一本书，避免同时读多个大文件


class BookError(Exception):
    """不支持这本书。提示信息是给使用者看的原因。"""


def _merge_small_caps(rows, body) -> None:
    """处理章节开头的大号首字母那一行：首字母单独一行，后面几个小型大写字母又各成一行。

    例如「T」「H」+「E PSYCHOLOGIST ARY」+「G Klein once told me …」原意是 The psychologist Gary Klein …。
    做法是把这一行的字符按横坐标重新排好再组词：小型大写字母恢复成小写，第一个词只保留首字母大写。
    只有在首字母所在行里确实有字号明显小于正文的字符时才处理，避免误伤普通的首字母缩写。
    """
    for cap in list(rows):
        text = cap["text"].strip()
        if len(text) != 1 or not text.isupper() or not cap.get("chars"):
            continue
        group = [cap] + [o for o in rows if o is not cap and o["top"] < cap["bottom"] and o["bottom"] > cap["top"]]
        if not any(c["size"] < body * 0.5 for o in group for c in o.get("chars", [])):
            continue
        chars = sorted((c for o in group for c in o["chars"]), key=lambda c: c["x0"])
        words, cur, prev = [], "", None
        for c in chars:
            if c["text"].isspace():
                continue
            # 间距明显大于字号的十分之一时，视为词与词之间的空格
            if cur and c["x0"] - prev["x1"] > 0.12 * min(c["size"], prev["size"]):
                words.append(cur)
                cur = ""
            cur += c["text"] if c["size"] >= body * 0.5 else c["text"].lower()
            prev = c
        if cur:
            words.append(cur)
        normal = next((o for o in group if o is not cap and not all(c["size"] < body * 0.5 for c in o["chars"])), cap)
        # 第一个词只保留首字母大写（TE → The），其余小型大写字母已经是小写
        words[0] = words[0][:1].upper() + words[0][1:].lower()
        line = {**normal, "text": " ".join(words), "x0": min(o["x0"] for o in group), "chars": [], "drop_cap": True}
        nxt = next((o for o in rows if o["top"] >= line["bottom"]), None)
        for o in group:
            rows.remove(o)
        rows.insert(rows.index(nxt) if nxt else len(rows), line)
        break


def _page_rows(lines) -> list:
    """一页里要保留的文字行：去掉空行和只有页码的行，并把被拆开的首字母接回去。"""
    rows = [l for l in lines
            if (l.get("text") or "").strip() and _HAS_TEXT.search(l["text"])
            and not _PAGE_NO.fullmatch(l["text"].strip())]
    if not rows:
        return []

    sizes = sorted(c["size"] for l in rows for c in l.get("chars", []))
    _merge_small_caps(rows, sizes[len(sizes) // 2] if sizes else 0)

    # 规则 2：单独一行的大写字母是被拆开的首字母，接回下一行
    merged = []
    i = 0
    while i < len(rows):
        t = _tidy(rows[i])
        nxt = _tidy(rows[i + 1]) if i + 1 < len(rows) else ""
        # 下一行开头的连续大写字母（如 FTER）是首字母后面的部分，恢复成小写
        caps = re.match(r"[A-Z]{2,}", nxt)
        if len(t) == 1 and t.isupper() and caps:
            rows[i + 1]["text"] = t + caps.group().lower() + nxt[len(caps.group()):]
            i += 1
            continue
        merged.append(rows[i])
        i += 1
    return merged


def _tidy(l) -> str:
    return re.sub(r"\s+", " ", l["text"]).strip()


def _paragraphs(rows, body_x0=None, body_w=None) -> list:
    """把一页的文字行分成段落，返回 [[这一段的行, ...], ...]（设计 D3）。

    body_x0、body_w 是这一页正文栏的左边界和宽度；不传时按这一页的行自己算。
    """
    if not rows:
        return []
    if body_x0 is None:
        # 正文左边界取最常见的起始位置（次数相同时取靠左的）；正文宽度取起始位置在这一列的行的八成分位
        lefts = [round(l["x0"]) for l in rows]
        best = max(lefts, key=lambda x: (lefts.count(x), -x))
        body_x0 = best
        widths = sorted(l["x1"] - body_x0 for l in rows if l["x0"] < body_x0 + 4)
        body_w = widths[min(len(widths) - 1, int(len(widths) * 0.8))] if widths else 0
    gaps = sorted(rows[k + 1]["top"] - rows[k]["bottom"] for k in range(len(rows) - 1))
    gap = gaps[len(gaps) // 2] if gaps else 0

    paras, cur, prev = [], [], None
    for l in rows:
        # 规则 4：缩进、上一行明显偏短、行距变大，都表示新的一段
        # （首字母那一行为了给大号首字母让位会整体上移，和下一行的间距偏大，不看行距）
        new_para = bool(cur) and (
            l["x0"] > body_x0 + 6
            or (body_w > 0 and prev["x1"] < body_x0 + body_w * 0.8)
            or (not prev.get("drop_cap") and l["top"] - prev["bottom"] > max(gap, 0) * 1.6 + 2))
        if new_para:
            paras.append(cur)
            cur = []
        cur.append(l)
        prev = l
    if cur:
        paras.append(cur)
    return paras


def _para_text(rows) -> str:
    """把一段的行连成一句话。"""
    cur = _tidy(rows[0])
    for l in rows[1:]:
        t = _tidy(l)
        # 规则 3：行尾连字符且下一行以小写字母开头，是同一个词被拆开
        if cur.endswith("-") and t[:1].islower():
            cur = cur[:-1] + t
        elif cur.endswith("—"):
            cur = cur + t
        else:
            cur = cur + " " + t
    return cur


def clean_lines(lines) -> str:
    """把一页的文字行合并成段落，段落之间用空行分隔（设计 D3）。

    lines 是 pdfplumber 的 extract_text_lines() 结果，每行带 text、x0、x1、top、bottom。
    """
    return "\n\n".join(_para_text(p) for p in _paragraphs(_page_rows(lines)))


# ---------- 排版：每一段的类型（正文、标题、图注、小字、图里的字）和图所在的位置 ----------
_CAPTION_RE = re.compile(r"^(figure|fig\.|table|chart)\s*\d", re.I)
BLOCK_TYPES = ("body", "title", "heading", "caption", "small", "figure")
FIGURE_RESOLUTION = 200                    # 截图每英寸的点数
_FIGURE_NAME = re.compile(r"\d{1,7}-\d{1,3}\.png")


def _row_size(l) -> float:
    cs = l.get("chars") or []
    return sum(c["size"] for c in cs) / len(cs) if cs else 0.0


def _row_bold(l) -> float:
    """这一行里加粗字符所占的比例。"""
    cs = l.get("chars") or []
    return sum(1 for c in cs if "bold" in (c.get("fontname") or "").lower()) / len(cs) if cs else 0.0


def _para_kind(text, size, bold, body) -> str:
    """按字号、粗细、大小写判断一段是不是标题或图注；都不是时返回空字符串。"""
    t = text.strip()
    if not t or len(t) > 120 or size <= body * 0.8:
        return ""                                              # 小字不当标题（注释、目录、索引）
    if size >= body * 1.25:
        return "title"
    # 以句号、逗号等收尾的是句子，不是标题（问号、叹号可以）
    if t.rstrip("\"'”’)]")[-1:] in ".,;:":
        return ""
    letters = [c for c in t if c.isalpha()]
    if not letters:
        return ""
    words = t.split()
    if bold >= 0.8 and len(words) <= 12 and t[0].isalpha():
        return "heading"
    if size >= body * 0.85:
        if t[0].isalpha() and not any(c.islower() for c in t) and (len(words) >= 2 or len(t) >= 8):
            return "heading"                              # 全部大写
        words = [w for w in words if w[:1].isalpha()]
        if 2 <= len(words) <= 8 and t[0].isupper() and sum(w[0].isupper() for w in words) >= len(words) * 0.8:
            return "heading"                              # 每个词的首字母大写
    return ""


def _label_like(l, body) -> bool:
    """图旁边的说明字：小字、加粗或全部大写的短行，并且不是图注。"""
    if _CAPTION_RE.match(_tidy(l)):
        return False
    t = _tidy(l)
    return _row_size(l) <= body * 0.8 or _row_bold(l) >= 0.8 or (len(t) <= 60 and t and not any(c.islower() for c in t))


def _figure_regions(rows, body, body_x0, body_w, images, rects, page_w, page_h) -> list:
    """找出这一页的图和表格所在的区域，每一项是 [左, 上, 右, 下]。"""
    regions = []
    for im in images:
        w, h = im["x1"] - im["x0"], im["bottom"] - im["top"]
        # 很小的、很扁的是标志和装饰；盖住整页的是底纹。这些都不截
        if w < body_w * 0.45 or h < w * 0.3 or (w > page_w * 0.8 and h > page_h * 0.8):
            continue
        regions.append([min(body_x0, im["x0"]), im["top"], max(body_x0 + body_w, im["x1"]), im["bottom"]])
    # 表格：连续的小字行。整页都是小字的（注释、索引）不算；有底色块压着的，或者这一页以正文为主时才算
    sizes = [_row_size(l) for l in rows]
    small = [0 < s <= body * 0.8 for s in sizes]
    heavy = sum(1 for s in sizes if s >= body * 0.85)
    table_page = heavy >= len(rows) * 0.25 or bool(rects)
    run = []

    def flush():
        if len(run) < 2 or not table_page or _CAPTION_RE.match(_tidy(run[0])):
            return
        top, bottom = run[0]["top"], run[-1]["bottom"]
        left, right = body_x0, body_x0 + body_w
        for r in rects:
            if r["top"] < bottom and r["bottom"] > top:
                top, bottom, left, right = min(top, r["top"]), max(bottom, r["bottom"]), min(left, r["x0"]), max(right, r["x1"])
        regions.append([left, top, right, bottom])

    in_caption = False
    for k, l in enumerate(rows):
        # 图注（从 FIGURE 9 这类行开始，到正文为止）不算表格里的字
        # 有底色块的表格，行之间空得很大、并且这一行没有压着底色块时，分成两块
        if not small[k]:
            in_caption = False
            flush()
            run = []
            continue
        if _CAPTION_RE.match(_tidy(l)):
            in_caption = True
        if in_caption:
            continue
        shaded = any(r["top"] < l["bottom"] and r["bottom"] > l["top"] for r in rects)
        if run and rects and not shaded and l["top"] - run[-1]["bottom"] > 40:
            flush()
            run = []
        run.append(l)
    flush()
    # 图上方、下方紧挨着的说明字（图的标题、坐标名）也算图的一部分
    for r in regions:
        growing = True
        while growing:
            growing = False
            above = [l for l in rows if l["bottom"] <= r[1] + 0.5]
            if above and r[1] - above[-1]["bottom"] < 36 and _label_like(above[-1], body):
                r[1], growing = above[-1]["top"], True
            below = [l for l in rows if l["top"] >= r[3] - 0.5]
            if below and below[0]["top"] - r[3] < 36 and _label_like(below[0], body):
                r[3], growing = below[0]["bottom"], True
    # 重叠的区域合成一块
    merged = []
    for r in sorted(regions, key=lambda r: r[1]):
        if merged and r[1] <= merged[-1][3]:
            m = merged[-1]
            m[0], m[1], m[2], m[3] = min(m[0], r[0]), min(m[1], r[1]), max(m[2], r[2]), max(m[3], r[3])
        else:
            merged.append(r)
    return merged


def _page_layout(page_no, rows, body, images, rects, page_w, page_h) -> dict:
    """一页的排版结果：{"page_no", "text", "blocks"}。

    blocks 是 {"types": 每一段的类型, "figures": [{"file", "before": 插在第几段之前, "box": 区域}]}。
    段落的划分和文字与 clean_lines 完全相同。
    """
    lefts = [round(l["x0"]) for l in rows]
    if not rows:
        return {"page_no": page_no, "text": "", "blocks": None}
    best = max(lefts, key=lambda x: (lefts.count(x), -x))
    widths = sorted(l["x1"] - best for l in rows if l["x0"] < best + 4)
    body_x0 = best
    body_w = widths[min(len(widths) - 1, int(len(widths) * 0.8))] if widths else 0
    paras = _paragraphs(rows, body_x0, body_w)
    regions = _figure_regions(rows, body, body_x0, body_w, images, rects, page_w, page_h)

    types = []
    for lines in paras:
        cs = [c for l in lines for c in l.get("chars") or []]
        size = sum(c["size"] for c in cs) / len(cs) if cs else body
        bold = sum(1 for c in cs if "bold" in (c.get("fontname") or "").lower()) / len(cs) if cs else 0.0
        # 图里的字已经在截图里，不再单独显示。正文字号的句子不算，哪怕它挨着图
        label = size <= body * 0.8 or all(_label_like(l, body) for l in lines)
        inside = all(any(r[1] <= (l["top"] + l["bottom"]) / 2 <= r[3] for r in regions) for l in lines)
        if label and inside:
            kind = "figure"
        else:
            text = _para_text(lines)
            kind = _para_kind(text, size, bold, body) or ("small" if size <= body * 0.8 else "body")
            if kind == "title" and len(text.strip()) < 2:
                kind = "body"                              # 单独一个大字母（首字母没接回去），不当标题
        # 图注被拆出的末尾碎片（以小写字母开头）跟着算图注
        if kind == "small" and (_CAPTION_RE.match(text) or (types[-1:] == ["caption"] and text[:1].islower())):
            kind = "caption"
        types.append(kind)

    figures = []
    for k, r in enumerate(regions):
        before = next((n for n, t in enumerate(types) if t != "figure" and paras[n][0]["top"] >= r[1] - 1), len(types))
        figures.append({"file": f"{page_no}-{k + 1}.png", "before": before,
                       "box": [max(0, r[0] - 4), max(0, r[1] - 4), min(page_w, r[2] + 4), min(page_h, r[3] + 4)]})
    return {"page_no": page_no, "text": "\n\n".join(_para_text(p) for p in paras),
            "blocks": {"types": types, "figures": figures}}


def _body_size(pages) -> float:
    """整本书正文的字号：全部页面的字符里出现最多的字号。"""
    counts = {}
    for rows in pages:
        for l in rows:
            for c in l.get("chars") or []:
                s = round(c["size"], 1)
                counts[s] = counts.get(s, 0) + 1
    return max(counts, key=counts.get) if counts else 0.0


def parse_pdf(path, progress=None) -> dict:
    """逐页提取文字并排版，返回 {"pages": [{page_no, text, blocks}], "page_count": 总页数}。

    progress(已处理页数, 总页数) 用来汇报进度；没有文字的页不保存。图在这一步只记下区域，
    由 save_figure_files 截成图片。
    """
    pages, scanned = [], []
    with pdfplumber.open(path) as pdf:
        total = len(pdf.pages)
        for i, page in enumerate(pdf.pages, 1):
            rows = _page_rows(page.extract_text_lines())
            scanned.append((i, rows, page.images, page.rects, page.width, page.height))
            if progress is not None:
                progress(i, total)
    body = _body_size([s[1] for s in scanned])
    for page_no, rows, images, rects, width, height in scanned:
        item = _page_layout(page_no, rows, body, images, rects, width, height)
        if item["text"]:
            pages.append(item)
    return {"pages": pages, "page_count": total}


def save_figure_files(path, pages, out_dir) -> int:
    """把每一页的图和表格所在的区域从 PDF 里截成图片，存到 out_dir。返回图片的张数。"""
    todo = [(p["page_no"], k + 1, f) for p in pages for k, f in enumerate(p["blocks"]["figures"])]
    if not todo:
        return 0
    os.makedirs(out_dir, exist_ok=True)
    scale = FIGURE_RESOLUTION / 72
    with pdfplumber.open(path) as pdf:
        for page_no in sorted({t[0] for t in todo}):
            sheet = pdf.pages[page_no - 1].to_image(resolution=FIGURE_RESOLUTION).original
            for no, k, fig in todo:
                if no != page_no:
                    continue
                left, top, right, bottom = fig["box"]
                pic = sheet.crop((int(left * scale), int(top * scale), int(right * scale + 1), int(bottom * scale + 1)))
                pic.save(os.path.join(out_dir, fig["file"]))
                fig["w"], fig["h"] = pic.size
                del fig["box"]
    return len(todo)


def _flatten_outline(items, reader, level=1) -> list:
    """把 pypdf 的目录（嵌套列表）整理成 [{title, level, start_page}]，页码从 1 开始。"""
    out = []
    for item in items:
        if isinstance(item, list):
            out += _flatten_outline(item, reader, level + 1)
            continue
        try:
            page = reader.get_destination_page_number(item)
            title = re.sub(r"\s+", " ", str(item.title)).strip()
        except Exception:
            continue
        if page is not None and title:
            out.append({"title": title[:200], "level": level, "start_page": page + 1})
    return out


def check_pdf(data) -> dict:
    """上传时立即检查：是不是 PDF、大小、有没有密码、有没有文字；顺便读出目录。不合格时抛出 BookError。

    返回 {"page_count": 总页数, "chapters": 目录}。
    """
    if not isinstance(data, (bytes, bytearray)) or not bytes(data).startswith(b"%PDF-"):
        raise BookError("请选择 PDF 文件")
    data = bytes(data)
    if len(data) > MAX_BOOK_BYTES:
        raise BookError("文件超过 50 MB")
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise BookError("PDF 设有打开密码，暂时不支持")
        total = len(reader.pages)
        if total == 0:
            raise BookError("这个 PDF 没有页面")
        # 抽查均匀分布的十页，都没有文字就按图片版处理
        sample = sorted({round(i * (total - 1) / 9) for i in range(10)})
        chars = sum(len((reader.pages[i].extract_text() or "").strip()) for i in sample)
        if chars < 20:
            raise BookError("这本书是图片版（没有文字层），暂时不支持")
        return {"page_count": total, "chapters": _flatten_outline(reader.outline, reader)}
    except BookError:
        raise
    except Exception:
        raise BookError("这个 PDF 文件无法读取，可能已经损坏")


def _bg_parse(book_id, chapters):
    """后台解析一本书：成功后保存目录和页面；失败时把原因写入书的信息。"""
    book = db.book_by_id(book_id)
    if book is None:
        return

    def progress(done, total):
        if done % 10 == 0 or done == total:
            db.update_book_progress(book_id, int(done * 100 / total))

    try:
        with _PARSE_LOCK:
            result = parse_pdf(_book_path(book["file_path"]), progress)
    except Exception:
        db.fail_book_parse(book_id, "解析失败，这本书可能已经损坏")
        return
    if not result["pages"]:
        db.fail_book_parse(book_id, "这本书是图片版（没有文字层），暂时不支持")
        return
    if not chapters:
        chapters = [{"title": "全文", "level": 1, "start_page": result["pages"][0]["page_no"]}]
    try:
        save_figure_files(_book_path(book["file_path"]), result["pages"], _figure_dir(book_id))
    except Exception:
        db.fail_book_parse(book_id, "解析失败，这本书可能已经损坏")
        return
    for p in result["pages"]:
        p["blocks"] = json.dumps(p["blocks"], ensure_ascii=False)
    db.finish_book_parse(book_id, chapters, result["pages"], result["page_count"])


def _book_path(name) -> str:
    """书的文件在磁盘上的位置：数据库里只存文件名。"""
    return os.path.join(BOOK_DIR, name)


def _figure_dir(book_id) -> str:
    """一本书的图截成图片后存放的文件夹：data/books/<书号>/。"""
    return os.path.join(BOOK_DIR, str(book_id))


def _check_layout(layout) -> str:
    """样式的取值；没有传时按原文样式，取值不对时按请求不合法处理。"""
    layout = "original" if layout is None else layout
    if layout not in BOOK_LAYOUTS:
        raise _bad_request()
    return layout


def upload_book(filename, data, layout=None) -> dict:
    """保存上传的 PDF，记一本书，并在后台开始解析。不支持的书抛出 BookError，不保存文件。"""
    layout = _check_layout(layout)
    info = check_pdf(data)
    data = bytes(data)
    title = os.path.splitext(os.path.basename((filename or "").replace("\\", "/")))[0].strip()[:200] or "未命名"
    name = f"{int(time.time() * 1000)}{random.randint(0, 0xFFFF):04x}.pdf"
    os.makedirs(BOOK_DIR, exist_ok=True)
    with open(_book_path(name), "wb") as f:
        f.write(data)
    book_id = db.add_book(1, title, name, _now(), layout)
    threading.Thread(target=_bg_parse, args=(book_id, info["chapters"]), daemon=True).start()
    return {**_with_layout(db.book_by_id(book_id)), "excerpt_count": 0, "word_count": 0}


def _with_layout(book) -> dict:
    """样式的列为空（上传时还没有这个功能）按原文样式返回。"""
    return {**book, "layout": book.get("layout") or "original"}


def my_books() -> list:
    return [_with_layout(b) for b in db.list_books(1)]


def get_my_book(book_id):
    """书的信息，带目录、标注、生词数和阅读位置；书不存在时返回 None。"""
    book = db.book_by_id(book_id)
    if book is None:
        return None
    return {**_with_layout(book), "chapters": db.book_chapters(book_id), "marks": db.book_marks(1, book_id),
            "word_count": len(db.book_words(1, book_id))}


def set_book_layout(book_id, layout) -> dict | None:
    """修改一本书的样式，返回书的最新信息；书不存在时返回 None。"""
    layout = _check_layout(layout)
    return get_my_book(book_id) if db.set_book_layout(book_id, layout) else None


def get_book_pages(book_id, start, end) -> list | None:
    """起始页码之间的页面文字；书不存在时返回 None。"""
    if db.book_by_id(book_id) is None:
        return None
    start, end = int(start), int(end)
    if start < 1 or end < start or end - start >= MAX_PAGE_RANGE:
        raise _bad_request()
    pages = []
    trans = db.book_translations(book_id)
    for p in db.book_pages(book_id, start, end):
        blocks = p.pop("blocks", None)
        if blocks:
            p["blocks"] = json.loads(blocks)
        p["trans"] = [trans.get((p["page_no"], n)) for n in range(len(_split_paras(p["text"])))]
        pages.append(p)
    return pages


# ---------- 整本书翻译（设计 D1–D3）：点了才开始，在后台按批进行，每批做完立即保存 ----------
_SENTENCE_END = re.compile(r"[.!?”’):;*…]$")       # 段落到这里已经是一句完整的话，和读书页接段用的规则相同
TRANSLATE_BATCH_WORDS = 1200                       # 一批最多这么多个英文词
TRANSLATE_RETRY_WAIT = 2                            # 一批翻译失败后，等多久再重试（秒）
_TRANSLATE_JOBS = {}                               # 书号 -> {"status", "stop", "error"}；任务状态只记在内存里
_TRANSLATE_LOCK = threading.Lock()


def _split_paras(text) -> list:
    """把一页的文字按空行分成段落，和读书页的划分相同。"""
    paras = text.split("\n\n")
    return paras[:-1] if text.endswith("\n\n") else paras


def translation_units(book_id) -> list:
    """这本书要翻译的段落，按顺序排列。每一项是 {"page_no", "para_no", "text", "chapter", "context"}。

    页面上的每一段各算一项（译文按页、按段落显示在它的右边）；被分页切断的后半段的 context 是前半段的英文；图里的文字不翻。
    """
    units, prev = [], None            # prev 是上一页最后一段的 (类型, 文字)；上一页没有排版信息时为 None
    starts = [c["start_page"] for c in db.book_chapters(book_id)]
    chapter = -1
    for p in db.book_pages(book_id, 1, 10 ** 9):
        paras = _split_paras(p["text"])
        blocks = json.loads(p["blocks"]) if p["blocks"] else None
        types = blocks["types"] if blocks and len(blocks["types"]) == len(paras) else None
        while chapter + 1 < len(starts) and starts[chapter + 1] <= p["page_no"]:
            chapter += 1
        shown = [n for n in range(len(paras)) if types is None or types[n] != "figure"]
        cont = bool(prev and types and shown and prev[0] == "body" and not _SENTENCE_END.search(prev[1])
                    and types[shown[0]] == "body")
        for n in shown:
            # 被分页切断的后半段单独翻译，context 是前半段的英文，只用来理解上下文
            units.append({"page_no": p["page_no"], "para_no": n, "text": paras[n], "chapter": chapter,
                          "context": prev[1] if cont and n == shown[0] else ""})
        prev = (types[shown[-1]], paras[shown[-1]]) if types and shown else None
    return units


def _translation_batches(units, done) -> list:
    """还没有译文的段落按顺序分批：每批最多 TRANSLATE_BATCH_WORDS 个英文词，并且不跨章节。done 是已有译文的段落集合。"""
    batches, batch, words, chapter = [], [], 0, None
    for u in units:
        if (u["page_no"], u["para_no"]) in done:
            continue
        size = len(u["text"].split())
        if batch and (u["chapter"] != chapter or words + size > TRANSLATE_BATCH_WORDS):
            batches.append(batch)
            batch, words = [], 0
        batch.append(u)
        words += size
        chapter = u["chapter"]
    if batch:
        batches.append(batch)
    return batches


def _translate_batch(batch):
    """让模型翻译一批段落，返回 (中文列表, 失败原因)；重试一次仍失败时返回 (None, 原因)。"""
    paras = [(i + 1, u["text"], u.get("context", "")) for i, u in enumerate(batch)]
    for attempt in range(2):
        try:
            return llm.translate_batch(paras), ""
        except llm.ModelError as exc:
            reason = "模型返回的内容不完整" if str(exc) == "bad output" else "模型调用失败（" + (exc.detail or str(exc)) + "）"
            if attempt == 0:
                time.sleep(TRANSLATE_RETRY_WAIT)
    return None, reason


def _translate_book(book_id) -> None:
    """后台任务：逐批翻译，每批结果立即保存；做完当前这一批后才响应停止。"""
    job = _TRANSLATE_JOBS[book_id]
    try:
        batches = _translation_batches(translation_units(book_id), db.book_translations(book_id))
        for batch in batches:
            if job["stop"]:
                break
            zh, reason = _translate_batch(batch)
            if zh is None:
                job.update(status="error", error=reason)
                return
            db.save_book_translations(book_id, [(u["page_no"], u["para_no"], z) for u, z in zip(batch, zh)], _now())
        job["status"] = "stopped" if job["stop"] else "done"
    except llm.ModelError:
        job.update(status="error", error="模型暂不可用")
    except Exception:
        job.update(status="error", error="翻译时出错")


def translation_status(book_id) -> dict:
    """翻译进度 {status, done, total, error}；书不存在时抛出 LookupError。"""
    if db.book_by_id(book_id) is None:
        raise LookupError("not found")
    # 先取出状态的值再数译文：任务先保存译文再更新状态，反过来会偶尔读到「已停止」但数字还是保存之前的
    job = _TRANSLATE_JOBS.get(book_id) or {}
    status = job.get("status")
    done, total = len(db.book_translations(book_id)), len(translation_units(book_id))
    if not status:
        status = "done" if total and done >= total else "none"
    return {"status": status, "done": done, "total": total, "error": job.get("error", "")}


def start_translation(book_id) -> dict:
    """开始翻译一本书并返回进度。书不存在抛出 LookupError；没有配置模型密钥抛出 llm.ModelError；
    另一本书正在翻译时抛出 BookError。这本书已经在翻译时不重复开始。"""
    book = db.book_by_id(book_id)
    if book is None:
        raise LookupError("not found")
    if not llm.api_key():
        raise llm.ModelError("model not configured")
    with _TRANSLATE_LOCK:
        job = _TRANSLATE_JOBS.get(book_id)
        if job and job["status"] == "translating":
            return translation_status(book_id)
        if any(j["status"] == "translating" for j in _TRANSLATE_JOBS.values()):
            raise BookError("另一本书正在翻译，等它翻译完或停止后再开始")
        _TRANSLATE_JOBS[book_id] = {"status": "translating", "stop": False, "error": ""}
        threading.Thread(target=_translate_book, args=(book_id,), daemon=True).start()
    return translation_status(book_id)


def stop_translation(book_id) -> dict:
    """请求停止：做完当前这一批就停下。这本书没有在翻译时只返回状态。"""
    job = _TRANSLATE_JOBS.get(book_id)
    if job:
        job["stop"] = True
    return translation_status(book_id)


def figure_path(book_id, name) -> str | None:
    """一张图的图片文件在磁盘上的位置；书不存在、文件名不对或文件不在时返回 None。"""
    if db.book_by_id(book_id) is None or not _FIGURE_NAME.fullmatch(name):
        return None
    path = os.path.join(_figure_dir(book_id), name)
    return path if os.path.isfile(path) else None


def relayout_book(book_id, progress=None) -> dict:
    """给已经上传的书补上段落类型和图（设计 D5）。

    页面里的文字不会被改动：先重新解析一遍，核对每一页的文字和原来完全一样，不一样时不保存，
    返回 {"ok": False, "pages": [文字对不上的页码]}。
    """
    book = db.book_by_id(book_id)
    if book is None:
        raise LookupError("书不存在")
    if book["status"] != "ready":
        raise ValueError("这本书还没有解析完成")
    path = _book_path(book["file_path"])
    result = parse_pdf(path, progress)
    old = dict(db.book_page_texts(book_id))
    new = {p["page_no"]: p["text"] for p in result["pages"]}
    bad = sorted(n for n, t in old.items() if new.get(n) != t) + sorted(n for n in new if n not in old)
    if bad:
        return {"ok": False, "pages": bad, "figures": 0}
    count = save_figure_files(path, result["pages"], _figure_dir(book_id))
    db.save_book_blocks(book_id, [(p["page_no"], json.dumps(p["blocks"], ensure_ascii=False)) for p in result["pages"]])
    return {"ok": True, "pages": [], "figures": count}


def _check_color(color) -> None:
    if color is not None and color not in BOOK_COLORS:
        raise _bad_request()


def add_mark(book_id, kind, page_no, start, end, color, note, text) -> dict:
    """新增高亮或收藏的句子。起止位置以这一页清洗后的文字为准，文字对不上时按请求不合法处理。"""
    book = db.book_by_id(book_id)
    if book is None:
        raise LookupError("not found")
    if kind not in MARK_KINDS:
        raise _bad_request()
    _check_color(color)
    note, text = (note or "").strip(), (text or "").strip()
    try:
        page_no, start, end = int(page_no), int(start), int(end)
    except (TypeError, ValueError):
        raise _bad_request()
    page_text = db.book_page_text(book_id, page_no) if page_no >= 1 else None
    if (page_text is None or start < 0 or end <= start or end > len(page_text) or not text
            or len(text) > MAX_MARK_TEXT or len(note) > MAX_MARK_TEXT):
        raise _bad_request()
    squash = lambda s: re.sub(r"\s+", "", s)
    if squash(text) != squash(page_text[start:end]):
        raise _bad_request()
    return db.add_book_mark(1, book_id, kind, page_no, start, end, color, note, text,
                            book["title"], _now())


def update_mark(book_id, mark_id, color, note) -> bool:
    """修改颜色或笔记；传 None 的项保持不变。书不存在时返回 False。"""
    if db.book_by_id(book_id) is None:
        return False
    _check_color(color)
    if note is not None and len(note) > MAX_MARK_TEXT:
        raise _bad_request()
    return db.update_book_mark(1, mark_id, color, note)


def delete_mark(book_id, mark_id) -> bool:
    if db.book_by_id(book_id) is None:
        return False
    return db.delete_book_mark(1, mark_id)


def save_position(book_id, page_no) -> bool:
    """记住读到了第几页；书不存在时返回 False。"""
    page_no = int(page_no)
    if page_no < 1:
        raise _bad_request()
    return db.save_book_position(1, book_id, page_no)


def book_word_list(book_id) -> list | None:
    if db.book_by_id(book_id) is None:
        return None
    return db.book_words(1, book_id)


def delete_my_book(book_id) -> bool:
    """删除一本书和它的文件。收藏的内容保留，由数据库层处理。"""
    path = db.delete_book(1, book_id)
    if path is None:
        return False
    try:
        os.remove(_book_path(path))
    except OSError:
        pass
    shutil.rmtree(_figure_dir(book_id), ignore_errors=True)
    return True


def study_word(form, book_id=None, fields=None, sentence="") -> dict:
    """把读书时选中的词加入背词（设计 D5）。

    词库里有的词直接用已有的编号；没有时用模型给的解释写入词库（来源 reader）。调用模型在事务之外。
    返回 {"word_id": 词号, "already": 是否已经在背词队列里, "created": 是否新写入了词库}。
    """
    w = normalise_form(form or "")[:40]
    if not _WORD_SHAPE.fullmatch(w):
        raise _bad_request()
    if book_id is not None and db.book_by_id(book_id) is None:
        raise LookupError("not found")
    head = Lemmatizer(db.word_forms()).lemma(w)
    fields = fields or None
    if db.word_by_head(head) is None:
        if fields is None or not (fields.get("meaning") or "").strip():
            answer = explain_word(w)                     # 事务外调用模型；模型不可用时抛出 llm.ModelError
            if not answer.get("found"):
                raise _bad_request()
            fields = {"phonetic": answer.get("phonetic") or "", "pos": answer.get("pos") or "",
                      "meaning": answer.get("meaning") or ""}
            candidate = normalise_form(answer.get("head") or "")
            head = candidate if _WORD_SHAPE.fullmatch(candidate) else w
    result = db.add_study_word(1, book_id, head, fields, (sentence or "").strip()[:MAX_SENTENCE], _now(),
                               date.today().isoformat())
    return {"ok": True, "word_id": result["word_id"], "already": result["already"], "created": result["created"]}


# --------------------------------------------------------------------------
# 收藏夹：把读书时选中的单词、词组、句子分类收藏
# --------------------------------------------------------------------------
COLLECTION_NAME_MAX = 40
MAX_ITEM_TEXT = 1000            # 收藏的文字、释义最多这么多字符
MAX_ITEM_SENTENCE = 400         # 原句最多保存这么多字符
_ITEM_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")
_ITEM_PHRASE = re.compile(r"[A-Za-z][A-Za-z'\-]*(?:\s+[A-Za-z][A-Za-z'\-]*){1,5}")


def collection_kind(text) -> str:
    """按文字的形状判断：word 是 1 个英文单词，phrase 是 2 到 6 个英文单词、不超过 60 个字符，其余是 sentence。"""
    t = text.strip()
    if _ITEM_WORD.fullmatch(t):
        return "word"
    if len(t) <= 60 and _ITEM_PHRASE.fullmatch(t):
        return "phrase"
    return "sentence"


def _item_meaning(kind, text, sentence) -> str:
    """单词优先用词库里的释义，词库里没有时和词组一起由模型生成。调用模型在事务之外；模型不可用时抛出 llm.ModelError。"""
    if kind == "word":
        head = Lemmatizer(db.word_forms()).lemma(normalise_form(text)[:40])
        row = db.word_by_head(head)
        if row is not None:
            return row.meaning or ""
        answer = explain_word(text)
        return (answer.get("meaning") or "") if answer.get("found") else ""
    return llm.explain_phrase(text, sentence)["meaning"]


def _item_sentence(page_text, start) -> str:
    """收藏的内容所在的段落（段落之间用空行分隔），作为原句。"""
    pos = 0
    for para in page_text.split("\n\n"):
        if pos <= start < pos + len(para):
            return para[:MAX_ITEM_SENTENCE]
        pos += len(para) + 2
    return ""


def collection_list() -> list:
    """收藏夹列表；第一次使用时自动有「默认收藏夹」。"""
    db.get_or_create_default_collection(1, _now())
    return db.collections(1)


def create_collection(name) -> dict:
    """新建收藏夹，名称 1 到 40 个字符；名称重复时抛出 ValueError("name taken")。"""
    n = (name or "").strip()
    if not n or len(n) > COLLECTION_NAME_MAX:
        raise _bad_request()
    db.get_or_create_default_collection(1, _now())
    row = db.add_collection(1, n, _now())
    if row is None:
        raise ValueError("name taken")
    return {**row, "item_count": 0}


def delete_collection(collection_id) -> None:
    """删除收藏夹和里面的全部内容。默认收藏夹不能删除；不存在时抛出 LookupError。"""
    result = db.delete_collection(1, collection_id)
    if result == "missing":
        raise LookupError("not found")
    if result == "default":
        raise _bad_request()


def collection_items(collection_id) -> list:
    """某个收藏夹的内容，新的在前，每条带 book_exists（原书是否还在）。"""
    if db.collection_by_id(1, collection_id) is None:
        raise LookupError("not found")
    rows = db.collection_items(1, collection_id)
    alive = db.existing_book_ids({r["book_id"] for r in rows if r["book_id"] is not None})
    return [{**r, "book_exists": r["book_id"] in alive} for r in rows]


def delete_collection_item(item_id) -> None:
    """删除一条收藏内容和它在书里的虚线标注；不存在时抛出 LookupError。"""
    if not db.delete_collection_item(1, item_id):
        raise LookupError("not found")


def save_collection_item(collection_id, form) -> dict:
    """收藏一条内容到收藏夹，返回 {"already": 是否之前已收藏, "item": 这条内容}。

    form 是 {text, book_id, page_no, start, end, meaning}：起止位置以这一页清洗后的文字为准；meaning 可选（翻译卡片里
    已经翻译好的结果，传了就不再调用模型）。kind 和原句由这里确定；释义按设计 D3 生成，调用模型在事务之外。
    书或收藏夹不存在抛出 LookupError，文字不合法抛出 ValueError，模型不可用抛出 llm.ModelError。
    """
    try:
        book_id, page_no, start, end = int(form["book_id"]), int(form["page_no"]), int(form["start"]), int(form["end"])
    except (KeyError, TypeError, ValueError):
        raise _bad_request()
    book = db.book_by_id(book_id)
    if book is None or db.collection_by_id(1, collection_id) is None:
        raise LookupError("not found")
    text, meaning = (form.get("text") or "").strip(), (form.get("meaning") or "").strip()
    if not text or len(text) > MAX_ITEM_TEXT or len(meaning) > MAX_ITEM_TEXT:
        raise _bad_request()
    page_text = db.book_page_text(book_id, page_no) if page_no >= 1 else None
    squash = lambda s: re.sub(r"\s+", "", s)
    if page_text is None or start < 0 or end <= start or end > len(page_text) or squash(text) != squash(page_text[start:end]):
        raise _bad_request()
    kind = collection_kind(text)
    sentence = _item_sentence(page_text, start)
    if not meaning and kind != "sentence":       # 事务外调用模型
        meaning = _item_meaning(kind, text, sentence)
    result = db.add_collection_item(1, collection_id, kind, text, meaning, sentence, book_id, book["title"],
                                    page_no, start, end, _now(), with_mark=kind == "sentence")
    return {"ok": True, "already": result["already"], "item": result["item"]}


# --------------------------------------------------------------------------
# 13. 学习图谱
# --------------------------------------------------------------------------
def study_graph() -> dict:
    """个人学习图谱：背过的词、收藏的句子、带笔记的标注，以及「包含」「提到」两种连线。

    每次调用都按当前的数据计算，所以修改或删除之后的结果总是最新的，也不会重复。
    默认只带至少有一条连线的词；句子和笔记全部返回。
    """
    words = db.studied_words(1)
    lem = Lemmatizer(db.word_forms())
    by_head = {normalise_form(w["head"]): w for w in words}

    def mentions(row, field) -> dict:
        """row 的 field 文字里出现了哪些背过的词：返回 {词号: 关系}，同一个词只算一次。"""
        found = {}
        for tok in tokenize(row[field]):
            w = by_head.get(lem.lemma(tok))
            if w is not None:
                found[w["word_id"]] = "contains" if field == "text" else "mentions"
        return found

    sentences = db.collected_sentences(1)
    notes = db.noted_marks(1)
    alive = db.existing_book_ids({r["book_id"] for r in sentences + notes if r["book_id"] is not None})

    nodes, edges, seen, linked = [], [], set(), set()
    for row in sentences:
        mark_id = row["mark_id"]
        node_id = "s:%s" % (mark_id if mark_id is not None else row["text"])
        if node_id in seen:
            continue
        seen.add(node_id)
        for word_id, rel in mentions(row, "text").items():
            edges.append({"from": node_id, "to": "w:%d" % word_id, "type": rel})
            linked.add(word_id)
        nodes.append({"id": node_id, "type": "sentence", "title": row["text"], "detail": "",
                      "book_exists": row["book_id"] in alive,
                      "jump": {"book_id": row["book_id"], "page_no": row["page_no"], "mark_id": mark_id}})
    for row in notes:
        node_id = "n:%d" % row["id"]
        if node_id in seen:
            continue
        seen.add(node_id)
        for word_id, rel in mentions(row, "note").items():
            edges.append({"from": node_id, "to": "w:%d" % word_id, "type": rel})
            linked.add(word_id)
        nodes.append({"id": node_id, "type": "note", "title": row["note"].strip(), "detail": row["text"],
                      "book_exists": row["book_id"] in alive,
                      "jump": {"book_id": row["book_id"], "page_no": row["page_no"], "mark_id": row["id"]}})
    nodes += [{"id": "w:%d" % w["word_id"], "type": "word", "title": w["head"], "detail": w["meaning"],
               "book_exists": None, "jump": {"word_id": w["word_id"]}}
              for w in words if w["word_id"] in linked]
    return {"nodes": nodes, "edges": edges}


def vocab_locate(word_id) -> dict | None:
    """一个词在词库里的位置（考试、它前面有几个词、词的详细信息和当前学习状态）；找不到时返回 None。"""
    found = db.word_position(word_id, EXAMS)
    if found is None:
        return None
    card = db.user_word(1, word_id) or {"state": "new", "stability": 0, "difficulty": 0, "reps": 0, "lapses": 0}
    found["word"].update({k: card[k] for k in ("state", "stability", "difficulty", "reps", "lapses")})
    found["word"]["status"] = card["state"]
    return found


def vocab_graph(user_id=1) -> dict:
    """知识图谱用的全部单词：词书列表，以及每个词的编号、拼写、释义、所属词书和是否学过。
    不属于任何词书的词归到「未分类」。"""
    learned = db.studied_word_ids(user_id)
    books = [{"id": exam, "name": name, "short": short} for exam, name, short in EXAM_BOOKS]
    books.append({"id": "other", "name": "未分类", "short": "未分类"})
    words = []
    for w in db.vocab_graph_words():
        tags = (w["exams"] or "").split()
        own = [exam for exam, _, _ in EXAM_BOOKS if exam in tags]
        words.append({"id": w["id"], "head": w["head"], "meaning": w["meaning"],
                      "books": own or ["other"], "learned": w["id"] in learned})
    return {"books": books, "words": words}


# --------------------------------------------------------------------------
# 10. 知识图谱：词根词缀关系
#    数据来自 MorphyNet（派生关系）和 Wiktionary 的构词分类（前缀、后缀、词源词根）。
# --------------------------------------------------------------------------
WIKTIONARY_API = "https://en.wiktionary.org/w/api.php"
RELATION_LIMIT = 30                                     # 每种类型的连线最多返回多少条
INFLECTION_SUFFIXES = {"s", "es", "ies", "ed", "ing"}   # MorphyNet 里混有的屈折变化，导入时跳过

_ROOT_CATEGORY = "English terms "
_ROOT_KINDS = (
    ("prefixed with ", "prefix"),
    ("suffixed with ", "suffix"),
    ("derived from the Proto-Indo-European root ", "root"),
)


def root_category(category):
    """Wiktionary 的分类名 → (关系类型, 词缀或词根的写法)；不是构词分类时返回 None。"""
    if not category.startswith(_ROOT_CATEGORY):
        return None
    rest = category[len(_ROOT_CATEGORY):]
    for prefix, kind in _ROOT_KINDS:
        if rest.startswith(prefix):
            return kind, rest[len(prefix):]
    return None


def _wiktionary_query(params):
    """请求一次 Wiktionary 接口并返回 JSON；网络出错时稍等后重试，几次都失败才报错。"""
    query = urllib.parse.urlencode({"format": "json", "formatversion": "2", **params})
    last = None
    for attempt in range(8):
        try:
            req = urllib.request.Request(WIKTIONARY_API + "?" + query, headers={
                "User-Agent": "EnglishBuddy/0.1 (vocabulary study; local use)",
            })
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            last = e
            time.sleep(min(60, 5 * 2 ** attempt))
    raise RuntimeError(f"Wiktionary 请求失败：{last}\n网络恢复后在同一条命令里用同一个输出文件重跑，会接着上次的进度继续。")


def _word_categories(titles):
    """一批词（至多 50 个）各自属于的构词分类，返回 {小写词头: [分类名]}；没有构词分类的词对应空列表。"""
    found = {}
    params = {"action": "query", "prop": "categories", "titles": "|".join(titles),
              "cllimit": "max", "clshow": "!hidden"}
    while True:
        data = _wiktionary_query(params)
        for page in data.get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            names = found.setdefault(page["title"].lower(), [])
            for cat in page.get("categories", []):
                name = cat["title"][len("Category:"):]
                if root_category(name) and name not in names:
                    names.append(name)
        cont = data.get("continue")
        if not cont:
            return found
        params.update(cont)


def fetch_roots(path):
    """按词库里的词分批查询 Wiktionary 的构词分类，存成 JSON 文件（需要联网）。
    每查完一批就把进度写进文件，所以中途断网后用同一个文件重跑，会接着上次的进度继续。
    返回有构词分类的词数。"""
    heads = [w["head"] for w in db.vocab_graph_words()]
    categories, fetched_at = {}, date.today().isoformat()
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            old = json.load(handle)
        categories = old.get("categories", {})
        fetched_at = old.get("fetched_at", fetched_at)
        if categories:
            print(f"接着上次的进度继续：已经查过 {len(categories)} 个词")

    def save():
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"source": "Wiktionary", "fetched_at": fetched_at, "categories": categories},
                      handle, ensure_ascii=False, indent=0)

    for start in range(0, len(heads), 50):
        batch = [h for h in heads[start:start + 50] if h not in categories]
        if batch:
            categories.update(_word_categories(batch))
            save()
            time.sleep(0.2)
        if start % 1000 == 0:
            print(f"已查询 {min(start + 50, len(heads))} / {len(heads)} 个词")
    print(f"抓取完成：{len(heads)} 个词里有构词分类的 {sum(1 for v in categories.values() if v)} 个，已存入 {path}")
    return len(categories)


def ingest_roots(morphynet_path, wiktionary_path):
    """把 MorphyNet 的派生关系和 fetch-roots 抓到的构词分类写入 word_relation（不联网，可以重复执行）。"""
    id_by_head = {w["head"]: w["id"] for w in db.vocab_graph_words()}
    rows, seen, skipped_inflection = [], set(), 0

    def add(head, kind, name, base_head=None):
        word_id = id_by_head.get(head.lower())
        if word_id is None:
            return
        base_id = id_by_head.get(base_head.lower()) if base_head else None
        key = (word_id, kind, name, base_id)
        if key not in seen:
            seen.add(key)
            rows.append({"word_id": word_id, "kind": kind, "name": name, "base_word_id": base_id})

    # MorphyNet：每行是 基词、派生词、基词词性、派生词词性、词缀、prefix 或 suffix
    with open(morphynet_path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 6:
                continue
            base, derived, _, _, affix, affix_kind = parts
            if affix_kind == "suffix" and affix in INFLECTION_SUFFIXES:
                skipped_inflection += 1
                continue
            add(derived, "derive", affix, base)

    # Wiktionary：抓取结果里的分类名
    with open(wiktionary_path, "r", encoding="utf-8") as handle:
        fetched = json.load(handle)
    for head, cats in fetched.get("categories", {}).items():
        for cat in cats:
            parsed = root_category(cat)
            if parsed:
                add(head, parsed[0], parsed[1])

    count = db.replace_word_relations(rows)
    by_kind = {}
    for row in rows:
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
    words_with = len({row["word_id"] for row in rows})
    print(f"导入完成：word_relation 共 {count} 行，涉及 {words_with} 个词")
    print("各类型行数：" + "，".join(f"{k} {by_kind[k]}" for k in ("derive", "prefix", "suffix", "root") if k in by_kind))
    print(f"跳过屈折变化 {skipped_inflection} 条")
    return {"rows": count, "words": words_with, "by_kind": by_kind, "skipped_inflection": skipped_inflection}


def vocab_relations(word_id, user_id=1):
    """一个词的词根词缀关系：它自己的派生、前缀、后缀、词源词根，以及和它相连的词库里的词。
    每种类型的连线最多返回 RELATION_LIMIT 条；词不存在时返回 None。"""
    word = db.word_by_id(word_id)
    if word is None:
        return None
    found = db.word_relations(word_id, user_id)
    info = {"derive": [], "prefix": [], "suffix": [], "root": []}
    seen = set()
    for row in found["own"]:
        if row["kind"] not in info or (row["kind"], row["name"], row["base_word_id"]) in seen:
            continue
        seen.add((row["kind"], row["name"], row["base_word_id"]))
        if row["kind"] == "derive":
            base = db.word_by_id(row["base_word_id"]) if row["base_word_id"] is not None else None
            info["derive"].append({"name": row["name"], "base": {"id": base["id"], "head": base["head"]} if base else None})
        else:
            info[row["kind"]].append(row["name"])
    for kind in ("prefix", "suffix", "root"):
        info[kind].sort()
    links, more = {}, {}
    for kind in ("derive", "prefix", "root"):
        items = [{"id": l["word_id"], "head": l["head"], "via": l["name"], "learned": l["learned"]}
                 for l in found["links"] if l["kind"] == kind]
        more[kind] = max(0, len(items) - RELATION_LIMIT)
        links[kind] = items[:RELATION_LIMIT]
    return {"word": {"id": word["id"], "head": word["head"]}, "info": info, "links": links, "more": more}

def main():
    init_db()
    if len(sys.argv) > 1 and sys.argv[1] == "relayout":
        # 给已经上传的书补上段落类型和图：python3 english_buddy.py relayout <书号>
        if len(sys.argv) < 3 or not sys.argv[2].isdigit():
            print("用法：python3 english_buddy.py relayout <书号>")
            return
        try:
            last = [-1]

            def progress(done, total):
                pct = int(done * 100 / total)
                if pct != last[0]:
                    last[0] = pct
                    print(f"解析进度 {pct}%", end="\r", file=sys.stderr)

            res = relayout_book(int(sys.argv[2]), progress)
        except LookupError:
            print("没有这本书")
            return
        except ValueError as e:
            print(e)
            return
        if res["ok"]:
            print(f"完成：{res['figures']} 张图")
        else:
            print("没有保存：这些页的文字和原来对不上 ->", res["pages"])
        return
    if len(sys.argv) > 1 and sys.argv[1] == "fetch-roots":
        if len(sys.argv) < 3:
            print("用法: python3 english_buddy.py fetch-roots <输出文件>")
            return
        fetch_roots(sys.argv[2])
        return
    if len(sys.argv) > 1 and sys.argv[1] == "ingest-roots":
        if len(sys.argv) < 4:
            print("用法: python3 english_buddy.py ingest-roots <morphynet.tsv> <wiktionary.json>")
            return
        ingest_roots(sys.argv[2], sys.argv[3])
        return
    if len(sys.argv) > 1 and sys.argv[1] == "ingest":
        if len(sys.argv) < 3:
            print("用法: python english_buddy.py ingest <ecdict.csv> [版本说明]")
            return
        version = sys.argv[3] if len(sys.argv) > 3 else ""
        if version in EXAMS or version == "ky":
            print("第二个参数是数据版本，不是考试标签。考试标签从 CSV 的 tag 字段读取。")
            print("例如: python english_buddy.py ingest ecdict.csv ecdict-1.0.28")
            return
        ingest_file(sys.argv[2], version)
        return
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        print("新增文章:", fetch_articles())
        return
    # 接口层在 api.py；建表和种子数据在服务启动时完成
    import uvicorn

    uvicorn.run("api:app", host="127.0.0.1", port=PORT, log_level="info")


if __name__ == "__main__":
    main()
