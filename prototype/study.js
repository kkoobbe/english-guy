/* 今日学习。词库选择、7 词一组、答满一定次数后当天不再出现。
   次数由背词难度决定（难 3 次、中 2 次、易 1 次），在一组开始时记在 run.passNeed 里，中途改难度不影响这一组。
   默认只用浏览器里的演示单词。后端可用时，页面先调用 useDeck：这时单词、新词数和待复习数来自后端，
   答对的评分通过 /api/review 保存，答错的词记进词库页的错题本或半熟词本。 */
var Study = (function () {
  var RECORDS = "eg.studyRecords";
  var RUN = "eg.studyRun";
  var LEARNED = "eg.studyLiveLearned";   // 今天从后端队列里学完的词，段落页还要用

  // 后端可用时不是 null：{ exam, words: {id: 卡片}, newIds: [], reviewIds: [], learnedIds: [] }
  var live = null;

  // 用 /api/deck 的结果替换演示单词。deck.source 必须是 "api"，演示数据不替换。
  function useDeck(deck, examId) {
    if (!deck || deck.source !== "api") return false;
    var data = { exam: examId, words: {}, newIds: [], reviewIds: [], learnedIds: [] };
    var add = function (list, ids) {
      (list || []).forEach(function (card) {
        data.words[card.id] = Object.assign({ example: "", books: [examId] }, card);
        ids.push(card.id);
      });
    };
    var saved = read(LEARNED, null);
    if (saved && saved.date === today() && saved.exam === examId) add(saved.cards, data.learnedIds);
    add(deck.newWords, data.newIds);
    add(deck.reviewWords, data.reviewIds);
    live = data;
    return true;
  }

  // 读取个性页的设置和今日队列。后端可用时返回 true，并已调用 useDeck。
  var bookTotals = {};
  function rememberTotals(payload) {
    (payload || []).forEach(function (exam) {
      (exam.books || []).forEach(function (book) {
        if (book && book.total) bookTotals[book.id] = book.total;
      });
    });
  }
  function loadBackend() {
    if (!window.API || !API.loadProfile) return Promise.resolve(false);
    return API.loadProfile()
      .then(function () {
        var books = window.API.fetchBooks
          ? API.fetchBooks().then(function (res) { if (res && res.code === 0) rememberTotals(res.data); })
          : Promise.resolve();
        return Promise.all([API.fetchDeck(), books]);
      })
      .then(function (res) { return res[0].code === 0 && useDeck(res[0].data, goalExam()); });
  }

  function isLive(examId) {
    return !!live && live.exam === examId;
  }
  function saveReview(wordId, rating) {
    if (window.API && API.submitReview) API.submitReview(wordId, rating);
  }

  function read(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw === null ? fallback : JSON.parse(raw);
    } catch (e) {
      return fallback;
    }
  }
  function write(key, value) {
    localStorage.setItem(key, JSON.stringify(value));
  }
  function today() {
    var date = new Date();
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }
  function pool(examId) {
    if (isLive(examId)) return Object.keys(live.words).map(function (id) { return live.words[id]; });
    var bookIds = DB.books.filter(function (book) { return book.exam === examId; }).map(function (book) { return book.id; });
    return DB.words.filter(function (word) {
      return word.books.some(function (id) { return bookIds.indexOf(id) !== -1; });
    });
  }
  function records() {
    var data = read(RECORDS, {});
    return data && typeof data === "object" ? data : {};
  }
  // 后端单词的编号和演示单词的编号会重复，本地记录分开存
  function recordsKey(examId) {
    return isLive(examId) ? examId + "@live" : examId;
  }
  function recordOf(examId, id) {
    var book = records()[recordsKey(examId)];
    return (book && book[String(id)]) || null;
  }
  function saveRecord(examId, id, patch) {
    var all = records();
    var key = recordsKey(examId);
    var book = all[key] || {};
    book[String(id)] = Object.assign({ reps: 0, status: "learning", day: "", lastResult: "" }, book[String(id)] || {}, patch);
    all[key] = book;
    write(RECORDS, all);
  }
  function profileLocal() {
    try {
      var raw = localStorage.getItem("eg.profileLocal");
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  }
  function goalExam() {
    var saved = profileLocal();
    if (saved && saved.exam) return saved.exam;
    return (window.DB && DB.user && DB.user.exam) || "cet6";
  }
  function profileDefault() {
    var saved = profileLocal();
    var fromSaved = saved ? parseInt(saved.dailyNew, 10) : 0;
    if (fromSaved >= 7) return fromSaved;
    var fromUser = window.DB && DB.user ? parseInt(DB.user.dailyNew, 10) : 0;
    return fromUser >= 7 ? fromUser : 7;
  }
  function quota() {
    return profileDefault();
  }
  function wordById(id) {
    if (live && Object.prototype.hasOwnProperty.call(live.words, id)) return live.words[id];
    for (var i = 0; i < DB.words.length; i++) if (DB.words[i].id === Number(id)) return DB.words[i];
    return null;
  }
  function shuffle(list) {
    var copy = list.slice();
    for (var i = copy.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var tmp = copy[i];
      copy[i] = copy[j];
      copy[j] = tmp;
    }
    return copy;
  }
  function markedToday(examId) {
    return pool(examId).filter(function (word) {
      var record = recordOf(examId, word.id);
      return record && record.status === "today";
    }).length;
  }
  function learnedToday(examId) {
    return pool(examId).filter(function (word) {
      var record = recordOf(examId, word.id);
      return record && record.status === "today" && record.day === today();
    }).length;
  }
  function remainingNew(examId) {
    // 后端每次都会给出「每日新词数」个新词，不管今天已经学了几个，所以每日新词数在本机统计
    if (isLive(examId)) return Math.min(live.newIds.length, Math.max(0, quota() - live.learnedIds.length));
    return Math.max(0, quota(examId) - learnedToday(examId));
  }
  function availableNew(examId) {
    return Math.min(remainingNew(examId), unusedNewIds(examId).length);
  }
  function unusedNewIds(examId) {
    if (isLive(examId)) return shuffle(live.newIds);
    var ids = pool(examId).filter(function (word) {
      var record = recordOf(examId, word.id);
      return !record || (record.status !== "today" && record.status !== "mastered");
    }).map(function (word) { return word.id; });
    return byPriority(examId, ids);
  }
  function reviewIds(examId) {
    if (isLive(examId)) return shuffle(live.reviewIds);
    var ids = pool(examId).filter(function (word) {
      var record = recordOf(examId, word.id);
      return record && record.status === "today" && record.day && record.day < today();
    }).map(function (word) { return word.id; });
    return byPriority(examId, ids);
  }
  function isPriority(examId, id) {
    var record = recordOf(examId, id);
    return !!(record && record.priority && record.status !== "mastered");
  }
  function byPriority(examId, ids) {
    var hot = [];
    var rest = [];
    ids.forEach(function (id) { (isPriority(examId, id) ? hot : rest).push(id); });
    return shuffle(hot).concat(shuffle(rest));
  }
  function yesterday() {
    var parts = today().split("-");
    var date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    date.setDate(date.getDate() - 1);
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }
  function readingWords(examId) {
    if (isLive(examId)) {
      // 后端的单词只要出现在演示段落里就算，不要求先在本地有记录
      return pool(examId).filter(function (word) {
        return (window.DB.passages || []).some(function (passage) {
          return (passage.words || []).indexOf(word.head) !== -1;
        });
      });
    }
    return pool(examId).filter(function (word) {
      var record = recordOf(examId, word.id);
      if (!record) return false;
      var listed = (window.DB.passages || []).some(function (passage) {
        return (passage.words || []).indexOf(word.head) !== -1;
      });
      if (!listed) return false;
      if (record.priority || record.lastResult === "wrong" || record.lastResult === "fuzzy") return true;
      if (record.day === today() || record.readingDay === today() || record.status === "today") return true;
      return false;
    });
  }
  function passagesFor(words) {
    var heads = words.map(function (word) { return word.head; });
    return (window.DB.passages || []).map(function (passage, index) {
      var matched = (passage.words || []).filter(function (head) { return heads.indexOf(head) !== -1; });
      if (!matched.length) return null;
      return {
        index: index,
        show: passage.show,
        title: passage.title,
        text: passage.text,
        words: passage.words,
        matched: matched,
      };
    }).filter(Boolean);
  }
  function priorityWords(examId) {
    return pool(examId).filter(function (word) {
      return isPriority(examId, word.id);
    });
  }
  function recordReading(examId, word, correct) {
    var record = recordOf(examId, word.id) || {};
    var patch = {
      reading: correct ? "ok" : "wrong",
      readingDay: today(),
      priority: correct ? !!record.priority : true,
    };
    if (!correct && record.status === "mastered") {
      patch.status = "today";
      patch.day = yesterday();
      patch.reps = 0;
      patch.lastResult = "wrong";
      patch.priority = true;
    } else if (!correct) {
      patch.lastResult = record.lastResult === "wrong" ? "wrong" : "fuzzy";
    }
    saveRecord(examId, word.id, patch);
    return recordOf(examId, word.id);
  }
  function chain(examId) {
    var waiting = reviewIds(examId).length;
    var reviewBusy = hasRun(examId, "review") || waiting > 0;
    var left = isLive(examId) ? Math.max(0, quota() - live.learnedIds.length) : availableNew(examId);
    var learnBusy = hasRun(examId, "new") || left > 0;
    var words = readingWords(examId);
    var passages = passagesFor(words);
    var pendingRead = words.filter(function (word) {
      var record = recordOf(examId, word.id);
      return !record || record.readingDay !== today();
    });
    var readBusy = !reviewBusy && !learnBusy && passages.length > 0 && pendingRead.length > 0;
    var next = reviewBusy ? "review" : learnBusy ? "new" : readBusy ? "read" : "done";
    var learned = progress(examId);
    return {
      next: next,
      waiting: waiting,
      remain: left,
      reviewBusy: reviewBusy,
      learnBusy: learnBusy,
      readBusy: readBusy,
      passages: passages,
      readingWords: words,
      pendingRead: pendingRead,
      priority: isLive(examId) ? [] : priorityWords(examId),
      mastered: learned.mastered,
      total: learned.total,
    };
  }
  function progress(examId) {
    var words = pool(examId);
    if (isLive(examId)) {
      // 后端只给出今天要学的词，所以这里统计的是今天的进度
      var left = live.newIds.length + live.reviewIds.length;
      return { mastered: live.learnedIds.length, total: left + live.learnedIds.length, waiting: live.reviewIds.length, live: true };
    }
    var mastered = words.filter(function (word) {
      var record = recordOf(examId, word.id);
      return record && record.status === "mastered";
    }).length;
    var waiting = reviewIds(examId).length;
    return { mastered: mastered, total: words.length, waiting: waiting };
  }
  // 过一个词需要的次数。功能上线前开始的旧过程没有 passNeed，按 3 次
  function passesNeeded(run) {
    return run.passNeed || 3;
  }
  function refill(run) {
    var need = passesNeeded(run);
    var active = (run.active || []).filter(function (id) { return (run.reps[id] || 0) < need; });
    if (run.mode === "review") {
      run.pool.forEach(function (id) {
        if (active.length >= 7) return;
        if (active.indexOf(id) === -1 && (run.reps[id] || 0) < need) active.push(id);
      });
    } else {
      while (active.length < 7 && run.introduced.length < run.target) {
        var next = run.pool.find(function (id) { return run.introduced.indexOf(id) === -1; });
        if (next == null) break;
        run.introduced.push(next);
        active.push(next);
        run.reps[next] = 0;
      }
    }
    run.active = active;
    run.tasks = active.map(function (id) {
      var kind = run.mode === "new" && !(run.reps[id] > 0) ? "learn" : "choice";
      return { id: id, kind: kind };
    });
    run.cursor = 0;
    run.phase = "choice";
  }
  function topUp(run) {
    if (run.mode === "review") {
      var need = passesNeeded(run);
      run.pool.forEach(function (id) {
        if (run.active.length >= 7) return;
        if (run.active.indexOf(id) === -1 && (run.reps[id] || 0) < need) {
          run.active.push(id);
          run.tasks.push({ id: id, kind: "choice" });
        }
      });
      return;
    }
    while (run.active.length < 7 && run.introduced.length < run.target) {
      var next = run.pool.find(function (id) { return run.introduced.indexOf(id) === -1; });
      if (next == null) break;
      run.introduced.push(next);
      run.active.push(next);
      run.reps[next] = 0;
      run.tasks.push({ id: next, kind: "learn" });
    }
  }
  function syncTask(run) {
    var task = run.tasks[run.cursor];
    run.phase = task ? task.kind : "choice";
  }
  function deferImmediate(run, id) {
    var task = run.tasks[run.cursor];
    if (!task || Number(task.id) !== Number(id) || task.kind === "learn") return;
    if (run.tasks.length < 2) return;
    run.tasks.push(run.tasks.splice(run.cursor, 1)[0]);
    if (run.cursor >= run.tasks.length) run.cursor = 0;
  }
  function deferSameWordSpell(run, id) {
    var task = run.tasks[run.cursor];
    if (!task || task.kind !== "spell" || Number(task.id) !== Number(id)) return;
    if (run.tasks.length > 1) {
      run.tasks.push(run.tasks.splice(run.cursor, 1)[0]);
      if (run.cursor >= run.tasks.length) run.cursor = 0;
      task = run.tasks[run.cursor];
      if (!task || task.kind !== "spell" || Number(task.id) !== Number(id)) return;
    }
    var other = null;
    var need = passesNeeded(run);
    run.active.some(function (item) {
      if (Number(item) !== Number(id) && (run.reps[item] || 0) < need) { other = item; return true; }
      return false;
    });
    if (other != null) run.tasks.splice(run.cursor, 0, { id: other, kind: "choice" });
  }
  function freshRun(examId, mode) {
    var ids = mode === "review" ? shuffle(reviewIds(examId)) : unusedNewIds(examId);
    var run = {
      exam: examId,
      mode: mode,
      date: today(),
      target: mode === "review" ? ids.length : Math.min(remainingNew(examId), ids.length),
      pool: ids,
      introduced: [],
      active: [],
      reps: {},
      cursor: 0,
      phase: "choice",
      taught: {},
      passNeed: (window.API && API.studyPassNeed) ? API.studyPassNeed() : 1,
    };
    if (mode === "review") {
      run.introduced = ids.slice();
      ids.forEach(function (id) { run.reps[id] = 0; });
    }
    refill(run);
    persist(run);
    return run;
  }
  function readRuns() {
    var raw = read(RUN, {});
    if (!raw || raw.exam) return {};
    return raw;
  }
  function runKey(examId, mode) {
    return isLive(examId) ? examId + ":live:" + mode : examId + ":" + mode;
  }
  function loadRun(examId, mode) {
    var run = readRuns()[runKey(examId, mode)];
    if (run && isLive(examId)) {
      // 后端今天给出的词和上次离开时可能不同，不在其中的词从这一轮里去掉
      var known = function (id) { return Object.prototype.hasOwnProperty.call(live.words, id); };
      run.pool = (run.pool || []).filter(known);
      run.introduced = (run.introduced || []).filter(known);
      run.active = (run.active || []).filter(known);
      run.tasks = (run.tasks || []).filter(function (task) { return known(task.id); });
    }
    if (run && run.date === today() && run.active && run.active.length) {
      if (!run.tasks || !run.tasks.length) {
        run.tasks = run.active.map(function (id) {
          var kind = run.mode === "new" && !(run.reps[id] > 0) ? "learn" : "choice";
          return { id: id, kind: kind };
        });
        run.cursor = 0;
      }
      if (run.mode === "new" && !run.taught) {
        run.taught = {};
        var need = passesNeeded(run);
        run.tasks = run.active.filter(function (id) { return (run.reps[id] || 0) < need; }).map(function (id) {
          return { id: id, kind: "learn" };
        });
        run.cursor = 0;
      }
      syncTask(run);
      persist(run);
      return run;
    }
    return freshRun(examId, mode);
  }
  function hasRun(examId, mode) {
    var run = readRuns()[runKey(examId, mode)];
    return !!(run && run.date === today() && run.active && run.active.length);
  }
  function persist(run) {
    var all = readRuns();
    all[runKey(run.exam, run.mode)] = run;
    write(RUN, all);
  }
  function currentTask(run) {
    if (!run || !run.tasks || !run.tasks.length) return null;
    return run.tasks[run.cursor] || run.tasks[0];
  }
  function currentWord(run) {
    var task = currentTask(run);
    if (!task) return null;
    return wordById(task.id);
  }
  function choicesFor(word, examId) {
    var sameBook = pool(examId).filter(function (item) { return item.id !== word.id; });
    var samePos = sameBook.filter(function (item) { return item.pos === word.pos; });
    var source = samePos.length >= 3 ? samePos : sameBook;
    var wrong = shuffle(source.filter(function (item) { return item.meaning !== word.meaning; })).slice(0, 3);
    while (wrong.length < 3) wrong.push(DB.words[wrong.length % DB.words.length]);
    return shuffle(wrong.map(function (item) { return item.meaning; }).concat([word.meaning]));
  }
  function listed(examId, pred) {
    var book = records()[recordsKey(examId)] || {};
    var out = [];
    Object.keys(book).forEach(function (id) {
      var record = book[id];
      if (!record || !pred(record)) return;
      var word = wordById(id);
      var head = record.head || (word && word.head) || "";
      if (!head) return;
      out.push({
        head: head,
        meaning: record.meaning || (word && word.meaning) || "",
        day: record.day || "",
      });
    });
    out.sort(function (a, b) { return a.head < b.head ? -1 : a.head > b.head ? 1 : 0; });
    return out;
  }
  function justToday(examId) {
    var day = today();
    return listed(examId, function (record) { return record.status === "today" && record.day === day; });
  }
  function masteredWords(examId) {
    return listed(examId, function (record) { return record.status === "mastered"; });
  }
  function bookWords(examId) {
    var bookIds = (window.DB.books || []).filter(function (book) { return book.exam === examId; }).map(function (book) { return book.id; });
    return (window.DB.words || []).filter(function (word) {
      return (word.books || []).some(function (id) { return bookIds.indexOf(id) !== -1; });
    });
  }
  function shiftIso(iso, delta) {
    var parts = iso.split("-");
    var date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
    date.setDate(date.getDate() + delta);
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate());
  }
  // 原型演示：这本词库里的词按几个日期摊开，方便查看搜索、日历和翻页。真实记住的词覆盖同词头的演示日期。
  function memoryDemo(examId) {
    var offsets = [0, -2, -5, -9, -14, -20];
    var real = {};
    listed(examId, function (record) { return record.status === "mastered" || record.status === "today"; }).forEach(function (item) {
      real[item.head.toLowerCase()] = item;
    });
    return bookWords(examId).map(function (word, index) {
      var kept = real[word.head.toLowerCase()];
      if (kept) return Object.assign({ phonetic: word.phonetic || "", example: word.example || "" }, kept);
      return {
        head: word.head,
        meaning: word.meaning || "",
        phonetic: word.phonetic || "",
        example: word.example || "",
        day: shiftIso(today(), offsets[index % offsets.length]),
      };
    }).sort(function (a, b) { return a.head < b.head ? -1 : a.head > b.head ? 1 : 0; });
  }
  function bookTotal(examId) {
    if (bookTotals[examId]) return bookTotals[examId];
    return pool(examId).length;
  }
  function finishWord(run, id) {
    var doneStatus = run.mode === "review" ? "mastered" : "today";
    var word = wordById(id);
    saveRecord(run.exam, id, {
      status: doneStatus, reps: passesNeeded(run), day: today(), lastResult: "ok", priority: false,
      head: word && word.head, meaning: word && word.meaning,
    });
    if (isLive(run.exam)) {
      // 一个词通过后，把它从今天的后端队列里去掉，并记一次「认识」
      live.newIds = live.newIds.filter(function (item) { return item !== id; });
      live.reviewIds = live.reviewIds.filter(function (item) { return item !== id; });
      live.learnedIds.push(id);
      var done = live.learnedIds.map(function (wordId) { return live.words[wordId]; });
      write(LEARNED, { date: today(), exam: run.exam, cards: done });
      // 这一轮里答错过这个词：记「模糊」，让它更快回到复习
      saveReview(id, run.missed && run.missed[id] ? 3 : 4);
    }
    run.active = run.active.filter(function (item) { return item !== id; });
    run.tasks = (run.tasks || []).filter(function (task) { return Number(task.id) !== Number(id); });
    if (run.cursor >= run.tasks.length) run.cursor = 0;
  }
  function settle(run, id) {
    if (!run.tasks.length) {
      var need = passesNeeded(run);
      var unfinished = run.active.filter(function (item) { return (run.reps[item] || 0) < need; });
      if (!unfinished.length) {
        var pending = run.mode === "review"
          ? run.pool.some(function (item) { return (run.reps[item] || 0) < need; })
          : run.introduced.length < run.target;
        if (!pending) return true;
        refill(run);
        return !run.tasks.length;
      }
      run.tasks = unfinished.map(function (item) {
        var kind = run.mode === "new" && !(run.reps[item] > 0) ? "learn" : "choice";
        return { id: item, kind: kind };
      });
      run.cursor = 0;
    }
    syncTask(run);
    return false;
  }
  function answer(run, correct) {
    var task = currentTask(run);
    if (!task) return { done: true };
    var id = task.id;
    run.tasks.splice(run.cursor, 1);
    if (run.cursor >= run.tasks.length) run.cursor = 0;
    if (task.kind === "learn") {
      run.taught = run.taught || {};
      run.taught[id] = true;
      run.tasks.push({ id: id, kind: "choice" });
      deferImmediate(run, id);
    } else if (task.kind === "choice") {
      if (!correct) {
        run.missed = run.missed || {};
        run.missed[id] = true;
        saveRecord(run.exam, id, { lastResult: "wrong", priority: true, status: (recordOf(run.exam, id) && recordOf(run.exam, id).status) || "learning" });
        run.tasks.push({ id: id, kind: "choice" });
      } else {
        run.tasks.push({ id: id, kind: "spell" });
        topUp(run);
        deferSameWordSpell(run, id);
      }
    } else if (!correct) {
      run.missed = run.missed || {};
      run.missed[id] = true;
      saveRecord(run.exam, id, { lastResult: "fuzzy", priority: true, status: (recordOf(run.exam, id) && recordOf(run.exam, id).status) || "learning" });
      run.tasks.push({ id: id, kind: "choice" });
    } else {
      run.reps[id] = (run.reps[id] || 0) + 1;
      if (run.reps[id] >= passesNeeded(run)) {
        finishWord(run, id);
        topUp(run);
      } else {
        run.tasks.push({ id: id, kind: "choice" });
      }
    }
    if (run.cursor >= run.tasks.length) run.cursor = 0;
    var done = settle(run, id);
    persist(run);
    return { done: done, word: wordById(id), reps: run.reps[id] || 0 };
  }
  // 答错一个词。后端的单词同时记一次评分：选错释义记「忘了」，拼错记「想不起」
  function fileMiss(word, status) {
    if (!word || (status !== "wrong" && status !== "fuzzy")) return false;
    var source = live ? "api" : "demo";
    if (live) saveReview(word.id, status === "wrong" ? 1 : 2);
    if (window.API && API.fileMiss) return API.fileMiss(word, status, source);
    return false;
  }
  function weakWords() {
    var all = records();
    var found = {};
    Object.keys(all).forEach(function (examId) {
      var book = all[examId];
      if (!book || typeof book !== "object") return;
      Object.keys(book).forEach(function (id) {
        var record = book[id];
        if (!record || record.status === "mastered") return;
        if (record.lastResult !== "wrong" && record.lastResult !== "fuzzy") return;
        var word = wordById(id);
        if (!word || found[word.head]) return;
        found[word.head] = {
          head: word.head,
          meaning: word.meaning,
          reason: record.lastResult === "fuzzy" ? "模糊" : "记错",
        };
      });
    });
    return Object.keys(found).map(function (head) { return found[head]; });
  }

  return {
    useDeck: useDeck,
    loadBackend: loadBackend,
    isLive: isLive,
    goalExam: goalExam,
    profileDefault: profileDefault,
    fileMiss: fileMiss,
    today: today,
    pool: pool,
    quota: quota,
    markedToday: markedToday,
    learnedToday: learnedToday,
    remainingNew: remainingNew,
    availableNew: availableNew,
    hasRun: hasRun,
    progress: progress,
    justToday: justToday,
    masteredWords: masteredWords,
    memoryDemo: memoryDemo,
    bookTotal: bookTotal,
    reviewIds: reviewIds,
    readingWords: readingWords,
    passagesFor: passagesFor,
    priorityWords: priorityWords,
    recordReading: recordReading,
    chain: chain,
    loadRun: loadRun,
    currentWord: currentWord,
    currentTask: currentTask,
    choicesFor: choicesFor,
    answer: answer,
    passesNeeded: passesNeeded,
    weakWords: weakWords,
    wordById: wordById,
  };
})();
