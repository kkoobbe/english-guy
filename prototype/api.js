/* api.js —— API 层。页面只调用 API.*，不直接请求后端。
   数据源开关决定数据从哪里来：
     "auto"（默认）先请求后端（/api/...），后端没启动或请求失败时改用演示数据；
     "demo" 完全不请求后端，只用 mock.js 里的演示数据。
   已接后端的函数：fetchDeck、submitReview、loadProfile、updateProfile、fetchArticles、fetchArticle、
   fetchExercises、submitAttempt、startNewExerciseSet、requestDueToday、lookupWord、
   setArticleFavorite、skipArticles、restoreArticles、fetchBooks、fetchWords。
   模型功能：explainWord、askModel（调用 DeepSeek；演示模式或后端不可用时返回失败，没有演示数据）。
   其余函数仍是演示数据或浏览器本地存储，等后端有了对应接口再接。 */

var DATA_SOURCE = "auto";

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function request(path, options) {
  var res = await fetch(path, options);
  if (!res.ok) { var err = new Error("HTTP " + res.status); err.status = res.status; throw err; }
  return res.json();
}

// 请求后端并转换成页面原本的结构；失败时在控制台输出一条提示，改用 fallback() 返回演示数据
async function fromBackend(path, convert, fallback, options) {
  if (DATA_SOURCE === "demo") return fallback();
  try {
    return { code: 0, data: convert(await request(path, options)) };
  } catch (err) {
    console.warn("[api.js] 后端不可用，以下改用演示数据：" + path + "（" + (err.message || err) + "）");
    return fallback();
  }
}

function post(path, body) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

// 只能由后端完成的操作（没有演示数据可以代替）：后端不可用时返回 code 不为 0，不改动任何数据
var BACKEND_DOWN = "后端未启动，请稍后重试";
var MODEL_DOWN = "模型暂不可用，请稍后重试";

async function mustBackend(run, message) {
  if (DATA_SOURCE === "demo") return { code: 1, message: "演示模式不支持这项操作" };
  try {
    return { code: 0, data: await run() };
  } catch (err) {
    console.warn("[api.js] 后端不可用，操作未生效：" + (err.message || err));
    return { code: -1, message: err && err.status === 503 ? MODEL_DOWN : (message || BACKEND_DOWN) };
  }
}

// 后端的学习偏好（考试、行业、兴趣、每日新词、文章来源比例、背词难度），缺的字段保持原值，只保存请求里传了的
var profile = null;

// 背词难度 → 过一个词需要的次数。难度取不到时按「易」
var STUDY_PASSES = { hard: 3, medium: 2, easy: 1 };
function studyPassNeed() {
  var level = window.DB && DB.user && DB.user.studyDifficulty;
  return STUDY_PASSES[level] || 1;
}

// GET /api/state → 取出学习偏好，写回 DB.user 供页面回填表单
async function loadProfile() {
  var fromBackend = false;
  if (DATA_SOURCE !== "demo") {
    try {
      var res = await request("/api/state");
      var u = res.user || {};
      profile = { exam: u.exam, industry: u.industry, interests: u.interests, daily_new: u.daily_new,
        gen_ratio: res.gen_ratio, study_difficulty: res.study_difficulty || "easy" };
      window.DB.user.exam = u.exam;
      window.DB.user.dailyNew = u.daily_new;
      window.DB.user.interests = String(u.interests || "").split(",").filter(Boolean);
      fromBackend = true;
      window.DB.user.genRatio = res.gen_ratio;
      window.DB.user.studyDifficulty = res.study_difficulty || "easy";
    } catch (err) {
      console.warn("[api.js] 后端不可用，学习偏好使用演示数据：（" + (err.message || err) + "）");
    }
  }
  if (!fromBackend) {
    try {
      var saved = JSON.parse(localStorage.getItem("eg.profileLocal") || "null");
      if (saved && saved.exam) {
        window.DB.user.exam = saved.exam;
        window.DB.user.dailyNew = saved.dailyNew;
      }
      if (saved) window.DB.user.studyDifficulty = saved.studyDifficulty || "easy";
    } catch (e) {}
  }
  if (!window.DB.user.studyDifficulty) window.DB.user.studyDifficulty = "easy";
  rememberProfile(window.DB.user);
  return window.DB.user;
}

function rememberProfile(user) {
  if (!user) return;
  var daily = parseInt(user.dailyNew != null ? user.dailyNew : user.daily_new, 10);
  if (!(daily >= 7)) daily = 7;
  var exam = user.exam || "cet6";
  user.exam = exam;
  user.dailyNew = daily;
  try {
    localStorage.setItem("eg.profileLocal", JSON.stringify({ exam: exam, dailyNew: daily, studyDifficulty: user.studyDifficulty || "easy" }));
  } catch (e) {}
}

function localDate() {
  var d = new Date();
  var p = function (n) { return (n < 10 ? "0" : "") + n; };
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
}

// 数据库里的卡片 → 页面用的词条（数据库没有例句，example 暂为空）
function convertCard(card) {
  return {
    id: card.id,
    head: card.head,
    phonetic: card.phonetic || "",
    pos: card.pos || "",
    meaning: card.meaning || "",
    example: card.example || "",
    state: card.state,
    due: card.due,
  };
}

// 数据库里的文章 → 页面用的文章（正文按空行拆成段落，页面按 hits 高亮）
function convertArticle(article) {
  var hits = article.hits || [];
  return {
    id: article.id,
    title: article.title,
    source: article.source,
    category: article.category,
    wordcount: article.wordcount,
    difficulty: article.difficulty || "",
    published: (article.published || article.fetched_at || "").slice(0, 10),
    favorite: !!article.favorite,
    hits: hits,
    reasons: article.reasons && article.reasons.length ? article.reasons : ["命中近期所学 " + hits.length + " 个词"],
    paragraphs: String(article.content || "").split(/\n\s*\n/).map(function (s) { return s.trim(); }).filter(Boolean),
  };
}

// GET /api/deck → { source, date, newWords[], reviewWords[] }；source 为 "api" 或 "demo"
async function fetchDeck(date) {
  var fallback = async function () {
    await delay(400);
    return { code: 0, data: Object.assign({ source: "demo" }, window.DB.deck) };
  };
  return fromBackend("/api/deck", function (data) {
    var cards = (data.deck || []).map(convertCard);
    var isNew = function (i) { return data.deck[i].state === "new"; };
    var deck = {
      source: "api",
      date: localDate(),
      newWords: cards.filter(function (c, i) { return isNew(i); }),
      reviewWords: cards.filter(function (c, i) { return !isNew(i); }),
    };
    window.DB.deck = deck;   // 阅读页的命中词释义浮层从这里查词
    return deck;
  }, fallback);
}

// POST /api/review { word_id, rating } → { next_due, interval, stability }
// rating: 1 忘了 / 2 想不起 / 3 模糊 / 4 认识（FSRS 四档）
async function submitReview(wordId, rating) {
  var fallback = async function () {
    await delay(500);
    var gapDays = { 1: 0, 2: 1, 3: 3, 4: 7 }[rating];
    return { code: 0, data: { word_id: wordId, next_due_days: gapDays } };
  };
  return fromBackend("/api/review", function (data) {
    return { word_id: wordId, next_due_days: data.interval, next_due: data.next_due };
  }, fallback, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ word_id: wordId, rating: rating }),
  });
}

// GET /api/articles → 每条带 hits[] 与 reasons[]
async function fetchArticles() {
  var fallback = async function () {
    await delay(400);
    return { code: 0, data: window.DB.articles };
  };
  return fromBackend("/api/articles", function (data) {
    return (data.articles || []).map(convertArticle);
  }, fallback);
}

// GET /api/article/{id} → 正文（前端按 hits[] 高亮命中词）
async function fetchArticle(id) {
  var fallback = async function () {
    await delay(300);
    var article = window.DB.articles.find((a) => a.id === Number(id));
    return article ? { code: 0, data: article } : { code: 404, message: "文章不存在" };
  };
  return fromBackend("/api/article/" + Number(id), convertArticle, fallback);
}

// GET /api/article/{id}/exercises → { set_id, exercises[] }；后端不可用时改用演示题（demo: true）
// 每道题：{ eid, type, title, stem, options[], explain, demo }；口语题另有 prompts[]、target_words[]、rubric[]
async function fetchExercises(articleId) {
  var fallback = async function () {
    await delay(600);
    var list = window.DB.exercises.filter((e) => e.articleId === Number(articleId)).map(function (e, i) {
      return Object.assign({}, e, { eid: "d" + i, demo: true, demoIndex: window.DB.exercises.indexOf(e) });
    });
    return { code: 0, data: { set_id: null, exercises: list, demo: true } };
  };
  return fromBackend("/api/article/" + Number(articleId) + "/exercises", function (data) {
    return { set_id: data.set_id, exercises: data.exercises || [], demo: false };
  }, fallback);
}

// POST /api/article/{id}/exercises → 为这篇文章生成新的一套题（「再来一组」）
async function startNewExerciseSet(articleId) {
  return mustBackend(function () {
    return post("/api/article/" + Number(articleId) + "/exercises").then(function (data) {
      return { set_id: data.set_id, exercises: data.exercises || [], demo: false };
    });
  });
}

// 提交一次答题。ex 是 fetchExercises 返回的一道题，choice 是所选选项的下标，setId 是这套题的编号
// → { correct, answer_index, explain, word?, word_id?, repeated? }
async function submitAttempt(ex, choice, setId) {
  if (ex.demo) {
    await delay(500);
    return { code: 0, data: { correct: choice === ex.answer, answer_index: ex.answer, explain: ex.explain } };
  }
  return mustBackend(() => post("/api/exercise/answer", { set_id: setId, eid: ex.eid, answer: choice }));
}

// POST /api/word/{word_id}/due-today → 把一个词放回今日队列
async function requestDueToday(wordId) {
  return mustBackend(() => post("/api/word/" + Number(wordId) + "/due-today"));
}

// GET /api/word/{form} → { found, head, phonetic, pos, meaning, examples[] }
// 后端不可用或演示模式：一律显示「暂无释义」
async function lookupWord(form) {
  var none = { found: false, form: form };
  return fromBackend("/api/word/" + encodeURIComponent(form), function (d) { return d; }, async function () { return none; });
}

// 模型功能没有演示数据：演示模式直接返回失败，后端或模型不可用时不改用演示数据
// POST /api/ai/word { word } → { found, head, phonetic, pos, meaning, example, source: "model" } 或 { found: false, form }
async function explainWord(word) {
  return mustBackend(() => post("/api/ai/word", { word: word }), MODEL_DOWN);
}

// POST /api/ai/text { action, text } → { ok, action, text, result }
async function askModel(action, text) {
  return mustBackend(() => post("/api/ai/text", { action: action, text: text }), MODEL_DOWN);
}

var MODEL_MAX_TEXT = 2000;   // 选中文字超过这个长度时不请求模型

// POST /api/article/{id}/favorite { favorite } → { ok }
async function setArticleFavorite(articleId, favorite) {
  return mustBackend(() => post("/api/article/" + Number(articleId) + "/favorite", { favorite: !!favorite }));
}

// POST /api/articles/skip → { ok, skipped }：清空推荐列表（只保留已收藏的）
async function skipArticles() {
  return mustBackend(() => post("/api/articles/skip"));
}

// POST /api/articles/restore → { ok }：再次推荐（取消全部略过并抓取新文章）
async function restoreArticles() {
  return mustBackend(() => post("/api/articles/restore"));
}

// GET /v1/stats/daily?from=&to= → 学习曲线与薄弱词
async function fetchStats() {
  await delay(400);
  // TODO: replace with fetch('/v1/stats/daily?from=&to=')
  return { code: 0, data: window.DB.stats };
}

// POST /api/profile { exam, industry, interests, daily_new, gen_ratio, study_difficulty } → { ok }
async function updateProfile(patch) {
  var save = async function () {
    Object.assign(window.DB.user, patch);
    if (patch.daily_new != null) window.DB.user.dailyNew = patch.daily_new;
    rememberProfile(window.DB.user);
    return { code: 0, data: window.DB.user };
  };
  // 演示模式或后端不可用：背词难度只保存在浏览器本地
  if (patch.study_difficulty !== undefined) window.DB.user.studyDifficulty = patch.study_difficulty;
  if (DATA_SOURCE === "demo") {
    await delay(600);
    if (patch.gen_ratio !== undefined) window.DB.user.genRatio = patch.gen_ratio;
    return save();
  }
  var payload = Object.assign({}, profile || {}, patch, {
    interests: Array.isArray(patch.interests) ? patch.interests.join(",") : patch.interests,
  });
  try {
    await request("/api/profile", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    profile = { exam: payload.exam, industry: payload.industry, interests: payload.interests, daily_new: payload.daily_new,
      gen_ratio: payload.gen_ratio, study_difficulty: payload.study_difficulty };
    if (patch.gen_ratio !== undefined) window.DB.user.genRatio = patch.gen_ratio;
  } catch (err) {
    console.warn("[api.js] 后端不可用，学习偏好只保存在本次浏览中：（" + (err.message || err) + "）");
    if (patch.gen_ratio !== undefined) window.DB.user.genRatio = patch.gen_ratio;
  }
  return save();
}

window.API = {
  delay,
  DATA_SOURCE,
  loadProfile,
  fetchDeck,
  submitReview,
  fetchArticles,
  fetchArticle,
  fetchExercises,
  submitAttempt,
  startNewExerciseSet,
  requestDueToday,
  lookupWord,
  explainWord,
  askModel,
  MODEL_MAX_TEXT,
  setArticleFavorite,
  skipArticles,
  restoreArticles,
  fetchStats,
  updateProfile,
  studyPassNeed,
};

/* ================= 以下为词库 / 图谱 / 兴趣 / AI 演示相关接口桩 =================
   使用者产生的状态（单词归类、兴趣记录、文章对话）存浏览器本地存储，键统一用 eg. 前缀。
   图片只保留在内存，不写入本地存储。 */

var LS = {
  wordStatus: "eg.wordStatus",
  wordCache: "eg.wordCache",
  interestNotes: "eg.interestNotes",
  discussion: "eg.discussion.",   // 后面拼文章 id
};

function readJSON(key, fallback) {
  try {
    var raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch (e) {
    return fallback;
  }
}

function writeJSON(key, value) {
  localStorage.setItem(key, JSON.stringify(value));
}

function findWord(wordId) {
  return window.DB.words.find(function (w) { return w.id === Number(wordId); }) || null;
}

// 归类 = 演示初始值 + 使用者在本地改过的部分
function statusMap() {
  return Object.assign({}, window.DB.statusInit, readJSON(LS.wordStatus, {}));
}

function decorate(word, map) {
  var status = map[word.id] || "learning";
  return Object.assign({}, word, {
    status: status,
    statusLabel: window.DB.statusLabels[status],
    reviews: window.DB.reviewLog[word.id] || [],
  });
}

function demoBooks() {
  var exams = window.DB.exams.map(function (exam) {
    var books = window.DB.books.filter(function (b) { return b.exam === exam.id; }).map(function (b) {
      return Object.assign({}, b, { progress: Math.round(b.learned / b.total * 100) });
    });
    return { id: exam.id, name: exam.name, short: exam.short, books: books };
  });
  return exams;
}

// bookIds 是一本或多本演示词书的编号
function demoWordPage(bookIds) {
  var map = statusMap();
  var list = window.DB.words.filter(function (w) {
    return w.books.some(function (id) { return bookIds.indexOf(id) !== -1; });
  }).map(function (w) { return decorate(w, map); });
  return { total: list.length, offset: 0, limit: list.length || 40, words: list };
}

// 本地归类按「来源:编号」保存。演示单词和数据库单词的编号会重复，所以分开存。
function wordKey(wordId, source) {
  return (source === "api" ? "api:" : "demo:") + wordId;
}

var KEPT_STATUS = { speak: 1, write: 1, read: 1 };   // 这三档归类不被「记错」覆盖

function liveStatus(wordId, source) {
  var snap = readJSON(LS.wordCache, {})[wordKey(wordId, source)];
  return snap && snap.status ? snap.status : "learning";
}

function rememberWord(word, source) {
  var cache = readJSON(LS.wordCache, {});
  cache[wordKey(word.id, source)] = {
    id: word.id,
    head: word.head,
    phonetic: word.phonetic || "",
    pos: word.pos || "",
    meaning: word.meaning || "",
    example: word.example || "",
    books: word.books || [],
    reviews: word.reviews || [],
    status: word.status || "learning",
  };
  writeJSON(LS.wordCache, cache);
}

// 背词或读段落时答错一个词：把它放进本地的错题本或半熟词本。已经是「会说 / 会写 / 会读」的词不动。
function fileMiss(word, status, source) {
  if (!word || (status !== "wrong" && status !== "fuzzy")) return false;
  var map = readJSON(LS.wordStatus, {});
  var cache = readJSON(LS.wordCache, {});
  var key = wordKey(word.id, source);
  var snap = cache[key];
  var current = snap && snap.status ? snap.status
    : source === "api" ? "learning"
    : map[String(word.id)] || (window.DB.statusInit || {})[word.id] || "learning";
  if (KEPT_STATUS[current]) return false;
  if (source !== "api") {
    map[String(word.id)] = status;
    writeJSON(LS.wordStatus, map);
  }
  cache[key] = {
    id: word.id,
    head: word.head,
    phonetic: word.phonetic || "",
    pos: word.pos || "",
    meaning: word.meaning || "",
    example: word.example || "",
    books: word.books || [],
    reviews: (snap && snap.reviews) || [],
    status: status,
  };
  writeJSON(LS.wordCache, cache);
  return true;
}

function cachedCollectedWords() {
  var cache = readJSON(LS.wordCache, {});
  return Object.keys(cache).map(function (id) {
    var word = cache[id];
    if (!word || !word.status || word.status === "learning") return null;
    return Object.assign({}, word, {
      reviews: word.reviews || [],
      statusLabel: window.DB.statusLabels[word.status],
    });
  }).filter(Boolean);
}

// GET /api/books → 按考试分组，每本带 learned / total / progress
async function fetchBooks() {
  if (DATA_SOURCE === "demo") {
    await delay(300);
    return { code: 0, data: demoBooks(), source: "demo" };
  }
  try {
    return { code: 0, data: await request("/api/books"), source: "api" };
  } catch (err) {
    console.warn("[api.js] 后端不可用，以下改用演示数据：/api/books（" + (err.message || err) + "）");
    return { code: 0, data: demoBooks(), source: "demo" };
  }
}

// GET /api/books/{exam}/words → 分页单词。归类只认本机收藏过的词，不用演示初始值。
async function fetchWords(bookId, offset, limit) {
  offset = offset || 0;
  limit = limit || 40;
  if (DATA_SOURCE === "demo") {
    await delay(350);
    return { code: 0, data: demoWordPage([bookId]), source: "demo" };
  }
  try {
    var body = await request(
      "/api/books/" + encodeURIComponent(bookId) + "/words?offset=" + offset + "&limit=" + limit
    );
    body.words = (body.words || []).map(function (word) {
      var status = liveStatus(word.id, "api");
      return Object.assign({ example: "", reviews: [], books: [bookId] }, word, {
        status: status,
        statusLabel: window.DB.statusLabels[status],
      });
    });
    return { code: 0, data: body, source: "api" };
  } catch (err) {
    console.warn("[api.js] 后端不可用，以下改用演示数据：/api/books/" + bookId + "/words（" + (err.message || err) + "）");
    // 这里的 bookId 是考试名，演示数据里没有同名词书，改用这个考试下的全部演示词书
    var examBooks = window.DB.books.filter(function (b) { return b.exam === bookId; }).map(function (b) { return b.id; });
    return { code: 0, data: demoWordPage(examBooks), source: "demo" };
  }
}

// GET /v1/words?status=wrong,fuzzy,speak,write,read → 按归类取词（statuses 为数组）
async function fetchWordsByStatus(statuses) {
  await delay(250);
  var map = statusMap();
  var list = window.DB.words.filter(function (w) { return statuses.indexOf(map[w.id] || "learning") !== -1; })
    .map(function (w) { return decorate(w, map); });
  return { code: 0, data: list };
}

// PATCH /v1/words/{id} { status } → { word_id, status }
// status: learning | wrong | fuzzy | speak | write | read
async function updateWordStatus(wordId, status) {
  await delay(300);
  if (!window.DB.statusLabels[status]) return { code: 400, message: "未知的归类" };
  var map = readJSON(LS.wordStatus, {});
  map[wordId] = status;
  writeJSON(LS.wordStatus, map);
  return { code: 0, data: { word_id: Number(wordId), status: status } };
}

// GET /v1/words/graph → 节点与连线；单词节点带 word（含 status / statusLabel）
async function fetchGraph() {
  await delay(400);
  var map = statusMap();
  var graph = window.DB.graph;
  var nodes = graph.nodes.map(function (n) {
    if (n.kind !== "word") return n;
    var w = window.DB.words.find(function (x) { return x.head === n.id; });
    return Object.assign({}, n, { word: w ? decorate(w, map) : null });
  });
  return { code: 0, data: { types: graph.types, nodes: nodes, edges: graph.edges } };
}

// ===== 兴趣记录（自问自答，供 AI 读取） =====
// GET /v1/interest-notes
async function fetchInterestNotes() {
  await delay(250);
  var list = readJSON(LS.interestNotes, null);
  // 首次读取：用演示数据初始化
  if (!Array.isArray(list)) {
    list = window.DB.interestSeed.map(function (n, i) { return Object.assign({ id: "n" + (i + 1) }, n); });
    writeJSON(LS.interestNotes, list);
  }
  return { code: 0, data: list };
}

// POST /v1/interest-notes { question, answer } → 新记录（带记录时间）
async function createInterestNote(payload) {
  await delay(400);
  var list = readJSON(LS.interestNotes, []);
  var note = {
    id: "n" + Date.now().toString(36),
    question: String(payload.question || "").trim(),
    answer: String(payload.answer || "").trim(),
    createdAt: new Date().toISOString(),
  };
  list.unshift(note);
  writeJSON(LS.interestNotes, list);
  return { code: 0, data: note };
}

// PATCH /v1/interest-notes/{id} { question, answer }
async function updateInterestNote(id, payload) {
  await delay(400);
  var list = readJSON(LS.interestNotes, []);
  var note = list.find(function (n) { return n.id === id; });
  if (!note) return { code: 404, message: "记录不存在" };
  note.question = String(payload.question || "").trim();
  note.answer = String(payload.answer || "").trim();
  note.editedAt = new Date().toISOString();
  writeJSON(LS.interestNotes, list);
  return { code: 0, data: note };
}

// DELETE /v1/interest-notes/{id}
async function deleteInterestNote(id) {
  await delay(300);
  var list = readJSON(LS.interestNotes, []).filter(function (n) { return n.id !== id; });
  writeJSON(LS.interestNotes, list);
  return { code: 0, data: { id: id } };
}

// ===== 图片追问（演示）=====
// POST /v1/images/describe { file_name } → { description, topics[], question }
// 只按文件名关键词匹配预写内容；图片本身不读取、不保存。
async function describeImage(fileName) {
  await delay(900);
  var cfg = window.DB.ai.image;
  var name = String(fileName || "").toLowerCase();
  var preset = cfg.presets.find(function (p) {
    return p.match.some(function (k) { return name.indexOf(k) !== -1; });
  }) || cfg.generic;
  return { code: 0, data: {
    description: preset.description,
    topics: preset.topics,
    question: cfg.askTemplate.replace("{a}", preset.topics[0]).replace("{b}", preset.topics[1]),
    demo: true,
  } };
}

// 使用者否认后继续追问（演示）。round 从 1 开始。
function reaskImage(topics, round) {
  var list = window.DB.ai.image.askAgain;
  var tpl = list[Math.min(round, list.length) - 1];
  return { code: 0, data: { question: tpl.replace("{a}", topics[0]), demo: true } };
}

// ===== 与 AI 探讨文章（演示）=====
function discussionKey(articleId) { return LS.discussion + articleId; }

// GET /v1/articles/{id}/discussion → 对话记录 [{ role, text }]
function loadDiscussion(articleId) {
  return readJSON(discussionKey(articleId), []);
}

// POST /v1/articles/{id}/discussion/messages { role, text } → 追加后的对话记录
async function appendDiscussion(articleId, message) {
  await delay(150);
  var list = readJSON(discussionKey(articleId), []);
  list.push({ role: message.role, text: message.text, at: Date.now() });
  writeJSON(discussionKey(articleId), list);
  return { code: 0, data: list };
}

// POST /v1/articles/{id}/discussion/reply { text } → { reply }（按关键词匹配预写回复）
async function replyDiscussion(articleId, text) {
  await delay(900);
  var cfg = window.DB.ai.discussion;
  var lower = String(text || "").toLowerCase();
  var hit = cfg.rules.find(function (r) {
    return r.keys.some(function (k) { return lower.indexOf(k.toLowerCase()) !== -1; });
  });
  return { code: 0, data: { reply: hit ? hit.reply : cfg.fallback, demo: true } };
}

function discussionOpener(articleId) {
  var openers = window.DB.ai.discussion.openers;
  return openers[articleId] || window.DB.ai.discussion.openerFallback;
}

// 语音转写（演示）：不调用语音识别，直接返回一条预设的转写文字
async function recognizeSpeech() {
  await delay(700);
  return { code: 0, data: { transcript: window.DB.ai.voiceSample, demo: true } };
}

// ===== 薄弱点分析（演示）=====
// POST /v1/analysis/weakness → { steps[{ name, detail, count }], items[{ title, problem, sources, advice }], closing }
// 四个步骤的读取数量取自真实的本地状态。
async function fetchWeaknessAnalysis() {
  await delay(300);
  var map = statusMap();
  var count = function (s) {
    return window.DB.words.filter(function (w) { return (map[w.id] || "learning") === s; }).length;
  };
  var wrong = count("wrong");
  var fuzzy = count("fuzzy");
  var notes = readJSON(LS.interestNotes, []).length;
  var chats = 0;
  Object.keys(localStorage).forEach(function (k) {
    if (k.indexOf(LS.discussion) !== 0) return;
    readJSON(k, []).forEach(function (m) { if (m.role === "user") chats++; });
  });
  var answered = (window.DB.exercises.length) ? 3 : 0;   // 演示：假定今天已完成 3 道题
  var cfg = window.DB.ai.analysis;
  var fill = function (s) {
    return s.replace("{wrong}", wrong).replace("{fuzzy}", fuzzy).replace("{notes}", notes).replace("{chats}", chats);
  };
  var steps = cfg.steps.map(function (name, i) {
    return { name: "读取" + name, count: [answered, chats, wrong + fuzzy, notes][i] };
  });
  var items = cfg.items.map(function (it) {
    return { title: it.title, problem: fill(it.problem), sources: it.sources, advice: it.advice };
  });
  return { code: 0, data: { steps: steps, items: items, closing: cfg.closing, demo: true } };
}

Object.assign(window.API, {
  fetchBooks,
  fetchWords,
  rememberWord,
  fileMiss,
  cachedCollectedWords,
  fetchWordsByStatus,
  updateWordStatus,
  fetchGraph,
  fetchInterestNotes,
  createInterestNote,
  updateInterestNote,
  deleteInterestNote,
  describeImage,
  reaskImage,
  loadDiscussion,
  appendDiscussion,
  replyDiscussion,
  discussionOpener,
  recognizeSpeech,
  fetchWeaknessAnalysis,
});

// ---------- 我的书：上传 PDF、读书标注 ----------
var BOOK_COLORS = ["yellow", "green", "blue", "red"];

// GET /api/mybooks → { books: [...] }
async function fetchMyBooks() {
  return mustBackend(async function () { return (await request("/api/mybooks")).books || []; });
}

// POST /api/mybooks?layout=（请求体是文件内容）→ 书的信息；被拒绝时 message 是原因，不保存文件
// layout 是这本书的样式：original 原文、bilingual 对照；不传按原文
async function uploadBook(file, layout) {
  if (DATA_SOURCE === "demo") return { code: 1, message: "演示模式不支持上传" };
  try {
    var res = await fetch("/api/mybooks" + (layout ? "?layout=" + encodeURIComponent(layout) : ""), {
      method: "POST",
      headers: { "Content-Type": "application/pdf", "X-Filename": encodeURIComponent(file.name) },
      body: file,
    });
    var body = await res.json().catch(function () { return {}; });
    if (!res.ok) return { code: -1, message: res.status === 400 && body.error ? body.error : BACKEND_DOWN };
    return { code: 0, data: body };
  } catch (err) {
    return { code: -1, message: BACKEND_DOWN };
  }
}

async function fetchMyBook(id) { return mustBackend(function () { return request("/api/mybooks/" + id); }); }
// GET /api/mybooks/{id}/pages?from=&to= → { pages: [{ page_no, text }] }
async function fetchBookPages(id, from, to) {
  return mustBackend(function () { return request("/api/mybooks/" + id + "/pages?from=" + from + "&to=" + to); });
}
async function deleteMyBook(id) { return mustBackend(function () { return request("/api/mybooks/" + id, { method: "DELETE" }); }); }
// PATCH /api/mybooks/{id}/layout → 书的最新信息
async function setBookLayout(id, layout) {
  return mustBackend(function () {
    return request("/api/mybooks/" + id + "/layout", {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ layout: layout }),
    });
  });
}
// mark: { kind: highlight, page_no, start, end, color, note, text }
async function addBookMark(id, mark) { return mustBackend(function () { return post("/api/mybooks/" + id + "/marks", mark); }); }
// patch: { color?, note? }，没传的项保持不变
async function updateBookMark(id, markId, patch) {
  return mustBackend(function () {
    return request("/api/mybooks/" + id + "/marks/" + markId, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch || {}),
    });
  });
}
async function deleteBookMark(id, markId) {
  return mustBackend(function () { return request("/api/mybooks/" + id + "/marks/" + markId, { method: "DELETE" }); });
}
async function saveBookPosition(id, pageNo) {
  return mustBackend(function () { return request("/api/mybooks/" + id + "/position", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ page_no: pageNo }),
  }); });
}
async function fetchBookWords(id) {
  return mustBackend(async function () { return (await request("/api/mybooks/" + id + "/words")).words || []; });
}
// ---------- 整本书翻译：开始后后台进行，每隔几秒查一次进度 ----------
// GET /api/mybooks/{id}/translate → { status, done, total, error }
async function fetchTranslation(id) {
  return mustBackend(function () { return request("/api/mybooks/" + id + "/translate"); });
}
// POST → 同上；这本书正在翻译时只返回进度。另一本书正在翻译时 message 是它的提示
async function startTranslation(id) {
  if (DATA_SOURCE === "demo") return { code: 1, message: "演示模式不支持这项操作" };
  try {
    return { code: 0, data: await post("/api/mybooks/" + id + "/translate") };
  } catch (err) {
    var status = err && err.status;
    return { code: -1, message: status === 409 ? "另一本书正在翻译，等它翻译完或停止后再开始"
      : status === 503 ? "没有配置模型密钥，暂时不能翻译" : BACKEND_DOWN };
  }
}
// POST /stop → 同上；做完当前这一批后停下
async function stopTranslation(id) { return mustBackend(function () { return post("/api/mybooks/" + id + "/translate/stop"); }); }
// ---------- 收藏夹：把读书时选中的单词、词组、句子分类收藏 ----------
// GET /api/collections → { collections: [{ id, name, is_default, item_count }] }
async function fetchCollections() {
  return mustBackend(async function () { return (await request("/api/collections")).collections || []; });
}
// 新建收藏夹；名称重复或不合法时提示「已经有同名收藏夹」
async function createCollection(name) {
  return mustBackend(function () { return post("/api/collections", { name: name }); }, "名称不能为空，也不能超过 40 个字");
}
async function deleteCollection(id) {
  return mustBackend(function () { return request("/api/collections/" + id, { method: "DELETE" }); });
}
// GET /api/collections/{id}/items → { items: [{ id, kind, text, meaning, sentence, book_title, page_no, mark_id, book_exists }] }
async function fetchCollectionItems(id) {
  return mustBackend(async function () { return (await request("/api/collections/" + id + "/items")).items || []; });
}
// item: { text, book_id, page_no, start, end, meaning? }；meaning 是翻译卡片里已经翻译好的结果，传了就不再调用模型
async function addCollectionItem(collectionId, item) {
  return mustBackend(function () { return post("/api/collections/" + collectionId + "/items", item); });
}
async function deleteCollectionItem(itemId) {
  return mustBackend(function () { return request("/api/collections/items/" + itemId, { method: "DELETE" }); });
}

Object.assign(window.API, {
  fetchCollections,
  createCollection,
  deleteCollection,
  fetchCollectionItems,
  addCollectionItem,
  deleteCollectionItem,
});
// 把读书时选中的词加入背词。extra: { phonetic, pos, meaning, sentence }，词库里没有这个词时用模型给的解释
async function addWordToStudy(word, bookId, extra) {
  return mustBackend(function () {
    return post("/api/word/study", Object.assign({ word: word, book_id: bookId }, extra || {}));
  });
}

Object.assign(window.API, {
  fetchMyBooks,
  uploadBook,
  fetchMyBook,
  fetchBookPages,
  deleteMyBook,
  setBookLayout,
  addBookMark,
  updateBookMark,
  deleteBookMark,
  saveBookPosition,
  fetchBookWords,
  fetchTranslation,
  startTranslation,
  stopTranslation,
  addWordToStudy,
});

// 学习图谱：GET /api/study-graph → { nodes[], edges[] }。没有演示数据，后端不可用时返回 code 不为 0
async function fetchStudyGraph() {
  return mustBackend(async function () { return request("/api/study-graph"); });
}
// GET /api/vocab/locate/{word_id} → { exam, offset, word }；词不存在或不在任何考试里时返回 404
async function locateWord(wordId) {
  return mustBackend(function () { return request("/api/vocab/locate/" + Number(wordId)); }, "这个词不在词库里");
}
// GET /api/vocab/graph → { books, words }；词库里的全部单词，知识图谱用
async function fetchVocabGraph() {
  return mustBackend(function () { return request("/api/vocab/graph"); });
}
// GET /api/vocab/relations?word_id= → { word, info, links, more }：一个词的词根词缀关系。没有演示数据
async function fetchVocabRelations(wordId) {
  return mustBackend(function () { return request("/api/vocab/relations?word_id=" + Number(wordId)); }, "这个词不在词库里");
}

Object.assign(window.API, {
  fetchStudyGraph,
  locateWord,
  fetchVocabGraph,
  fetchVocabRelations,
});
