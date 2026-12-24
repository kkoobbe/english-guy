# English Buddy · Baseline（无 AI 版）

一个能跑的最小闭环：**按考试分好的词表 → 间隔重复背词 → 用你最近学的词去选文章 → 读完自动出题**。
全程不依赖任何大模型 API。需要 Python 3.11+，以及 FastAPI、uvicorn、SQLAlchemy 2.x（其余只用标准库）。

```bash
python3 -m pip install -r ../requirements.txt   # 在 app/ 目录下执行；在仓库根目录则去掉 ../
python3 english_buddy.py                        # 启动 → http://127.0.0.1:8777
```

第一次运行会自动建库（SQLite，同目录 `english_buddy.db`）并写入 61 个种子词 + 3 篇种子文章，所以**断网也能立刻看到完整流程**。

启动后浏览器打开的是 `prototype/` 下的原型页面，接口在 `/api/...`（见第 5 节）。

---

## 1. 已经跑通的四件事

| 模块 | 做了什么 | 关键设计 |
|---|---|---|
| 词表分库 | `cet4 / cet6 / kaoyan / ielts / toefl` 五套标签，一词可属多套 | 一条 SQL 就能筛任意考试；支持从开源词库整体导入（见第 4 节） |
| 背单词 | FSRS 间隔重复，4 档评分（忘了/模糊/记得/太简单），每日新词数可配 | 卡片状态落库（stability / difficulty / due），第二天自动排进队列 |
| 阅读推荐 | 按「近 7 天所学词的覆盖率 + 行业兴趣 + 生词率(i+1)」给每篇文章打分排序 | 文章里命中的目标词在前端高亮，用户能一眼看出"这篇是给我准备的" |
| 读后练习 | 完形填空 / 细节判断(True-False) / 词义匹配 / 口语题 | 全部由规则生成，题目答案可追溯（挖的就是你学过的词） |

## 2. 目录

```
app/
├── english_buddy.py     # 应用：算法、推荐、出题、词库导入和命令行入口（不含 HTTP）
├── api.py               # 接口层（FastAPI）：`/api/` 路由，同时提供 prototype/ 下的原型页面
├── db/                  # 数据库层：表结构、连接配置、全部查询和写入
│   ├── models.py        #   表结构定义
│   ├── session.py       #   连接配置（换数据库只改这里）
│   └── queries.py       #   全部查询和写入
├── tests/test_api.py    # 接口测试（pytest）
├── english_buddy.db     # 运行时生成（SQLite）
└── README.md
```

业务逻辑在 `english_buddy.py`，HTTP 接口在 `api.py`，两者分开。数据库操作统一放在 `db/`，业务代码不直接写 SQL，规则见《技术选型决策清单.md》第 7 节。默认使用 SQLite；设置环境变量 `ENGLISH_BUDDY_DB_URL` 可以切换到其他数据库。

运行接口测试（使用临时数据库，不会改动 `english_buddy.db`）：

```bash
cd app && python3 -m pytest
```

---

## 3. 四个核心算法

### 3.1 词形归一（决定"覆盖"算得准不准）

同一个词在文章里可能是 `maintain / maintains / maintained / maintaining`。匹配前必须归一到原形，否则覆盖率会漏算——这是这类产品最容易做错的一步。

实现：先用词库里的 `exchange` 字段建 `变形 → 原形` 表（ECDICT 自带这个字段），查不到再走后缀规则（`-s / -es / -ed / -ing / -ly / -er / -est`，且要求剩余长度 ≥3 防误伤）。

### 3.2 FSRS 调度

```
R = (1 + FACTOR · t / S) ^ DECAY        # 可提取概率
S' = S · (1 + e^{w8} · (11-D) · S^{-w9} · (e^{w10·(1-R)} - 1) · hard · easy)
I  = (S / FACTOR) · (R_target^{1/DECAY} - 1)
```
`FACTOR = 19/81`，`DECAY = -0.5`，`R_target = 0.9`。

**上线前换成 `py-fsrs`**（MIT，21 参数，接口几乎一样），我们这个简化版只是为了让你看清状态机怎么流转。

### 3.3 推荐文章打分

```
score = 3.2 × 覆盖率 + 1.6 × 兴趣匹配 + 1.2 × 难度适配 + 0.6 × 篇幅
```
- **覆盖率** = 命中的近期词 / 近期学过总词数。这是"为什么推荐给你"的唯一硬理由。
- **兴趣匹配** = 文章分类命中画像（+1.0），加上细分关键词在正文中出现（每个 +0.25，上限 1.0）。
- **难度适配** = 生词率落在 **4%~12%** 给满分，越偏离越低。这就是 Krashen 的 i+1 变成可计算参数。
- **篇幅** = 180~600 词满分。

一个重要假设：**目标考试以下的词视为已掌握**（考六级时四级词算认识）。没有这个假设，生词率会算成 90%+，i+1 直接失效。为了让这个假设成立，你得先把真实词库导进来（见下）。

### 3.4 练习生成（规则版，不用 AI）

| 题型 | 生成逻辑 | 为什么可靠 |
|---|---|---|
| 完形填空 | 在文中挖掉你近 7 天学过的词；干扰项 = 同词性 + 词频最接近的 3 个词 | 干扰项难度可控，不会靠猜 |
| 细节判断 | 取含目标词的句子，一半保持原样(T)、一半做事实篡改(F)：数字×2 / 反义词替换 / 比较级翻转 / 插入否定 | 答案由规则决定，可回溯 |
| 词义匹配 | 目标词 + 3 个同词性中文释义 | 直接检验"背过的意思记住没" |
| 口语题 | 用「文章主题 + 目标词 + 你的行业」套模板出 3 题 + 自评清单 | 先解决"开口"这件事，评分留给 AI 层 |

> 细节判断题的当前短板：篡改靠词表，遇到长难句会改得生硬。这正是最该交给 LLM 的第一个环节。

练习题在后端保存和判分：一套题整份存进 `saved_exercise_set`，发给浏览器的内容去掉答案、每道题带编号；判分时按编号从保存的题里取答案，每次作答写入 `answer_log`。口语题不在后端判分，也不写答题记录。收藏和略过存在 `article_status`，文章来源比例和背词难度存在 `user_setting`。这三张表是后加的，服务启动时自动创建，已有的数据库文件不用处理。

---

## 4. 换真实词库（关键一步）

内置 61 个词只够看流程。五本考试词表在仓库的 `data/exam-vocabulary.csv`（来自 [ECDICT](https://github.com/skywind3000/ECDICT)，MIT，© Linwei）。在 `app/` 下执行：

```bash
python english_buddy.py ingest ../data/exam-vocabulary.csv ecdict-exam
```

完整的 `ecdict.csv`（约 77 万条）也可以用同一条命令导入，那个文件不放进仓库。

考试标签从 CSV 的 `tag` 读取。`cet4`、`cet6`、`ielts`、`toefl` 原样保存，考研的 `ky` 记为 `kaoyan`。没有这五个标签的行不入库。已有词头会合并释义和标签，已有的学习记录保留。不写入 `frq`、柯林斯星级和牛津标记。

导入后词库页按五个考试各显示一本词表；`GET /api/state` 的 `exams` 里能看到词数。例句仍为空，等以后用 word-atlas 按词头补充。

### 导入词根词缀关系

知识图谱的连线需要先导入关系数据，来源、许可和两条命令的说明见仓库根目录 `README.md` 的「词根词缀关系」一节。在 `app/` 下执行：

```bash
python english_buddy.py fetch-roots ../data/wiktionary-roots.json                           # 抓取 Wiktionary 的构词分类（需要联网）
python english_buddy.py ingest-roots ../data/eng.derivational.v1.tsv ../data/wiktionary-roots.json   # 导入关系
```

导入前先清空 `word_relation` 表，所以可以重复执行。没有导入时，知识图谱仍能显示全部单词，只是点中一个词后详情里写「没有找到相关的词」。

---

## 5. API

接口由 `api.py`（FastAPI）提供，出错时返回 `{"error": ...}`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/books` | 五个考试的词书、词数和已学数 |
| GET | `/api/books/{exam}/words` | 该考试的单词，`offset` 与 `limit` 分页 |
| GET | `/api/state` | 画像 + 学习统计 + 各考试词库规模 + 文章来源比例 `gen_ratio` + 背词难度 `study_difficulty`（`hard` / `medium` / `easy`，默认 `easy`） |
| POST | `/api/profile` | 只保存请求里传了的项：传了 `exam` 才保存考试/行业/兴趣/每日新词；可选 `gen_ratio`（0 到 100 的整数，超出范围按 50）；可选 `study_difficulty`（取值不在三者之内时返回错误，并且不保存任何偏好） |
| GET | `/api/deck` | 今日队列（到期复习 + 新词） |
| POST | `/api/review` | `{word_id, rating:1-4}` → 返回下次到期日 |
| GET | `/api/articles` | 推荐文章（含 score / hits / reasons / favorite）；不返回已略过的，已收藏的排最前 |
| GET | `/api/article/{id}` | 正文 + 命中词 + favorite |
| GET | `/api/article/{id}/exercises` | 已保存的一套题（`set_id` + `exercises`，不含答案）；没有时生成并保存 |
| POST | `/api/article/{id}/exercises` | 生成并保存新的一套题（「再来一组」） |
| POST | `/api/exercise/answer` | `{set_id, eid, answer}` → 判分结果，并写入答题记录；重复提交按第一次的选择返回 |
| POST | `/api/word/{word_id}/due-today` | 把一个词放回今日队列（只改到期时间） |
| GET | `/api/word/{form}` | 按原形查词：释义 + 最多三句例句（取自已保存的文章） |
| POST | `/api/ai/word` | `{word}` 请模型解释词库里没有的词；不是单词时返回 `{found: false, form}` |
| POST | `/api/ai/text` | `{action: explain / translate / summarize, text}` 请模型处理选中的英文，返回中文结果 |
| POST | `/api/article/{id}/favorite` | `{favorite: true/false}` 收藏或取消收藏 |
| POST | `/api/articles/skip` | 清空推荐：把当前推荐里未收藏的文章标记为略过 |
| POST | `/api/articles/restore` | 再次推荐：取消全部略过，并抓取一次新文章 |
| POST | `/api/fetch` | 后台抓 RSS（异步，不阻塞） |
| GET | `/api/fetch/status` | 抓取进度 |
| GET | `/api/mybooks` | 我上传的书（状态 `parsing` / `ready` / `failed`、解析进度、收藏句数、生词数） |
| POST | `/api/mybooks?layout=<样式>` | 上传 PDF：请求体是文件内容，文件名放在请求头 `X-Filename`（URL 编码）；`layout` 是书的样式（`original` 原文、`bilingual` 对照），不传按原文。不支持的书或样式取值不对时返回 400，不保存文件 |
| GET | `/api/mybooks/{id}` | 书的信息（含样式 `layout`）、目录、标注和阅读位置 |
| PATCH | `/api/mybooks/{id}/layout` | `{layout: "original" 或 "bilingual"}` 修改一本书的样式，返回书的最新信息；取值不对返回 400 |
| GET | `/api/mybooks/{id}/pages?from=&to=` | 起始页码之间的页面，一次最多 300 页；每页有 `text`（段落用空行分隔）、`blocks`（段落类型 `types`、图的位置 `figures`；没有重新排版过的书为 `null`）和 `trans`（与段落顺序相同的译文数组，没有译文的段落是 `null`） |
| POST | `/api/mybooks/{id}/translate` | 开始翻译：在后台逐批调用模型，每批做完立即保存；返回 `{status, done, total, error}`。这本书已经在翻译时只返回进度，不重复开始；书不存在 404，没有配置模型密钥 503（不开始），另一本书正在翻译 409 |
| POST | `/api/mybooks/{id}/translate/stop` | 请求停止翻译：做完当前这一批后停下，已翻好的段落保留；书不存在 404 |
| GET | `/api/mybooks/{id}/translate` | 翻译进度 `{status, done, total, error}`：`status` 是 `none`（没有开始）、`translating`、`stopped`、`done`、`error` 之一，`done` 和 `total` 是已翻译和要翻译的段数（被分页切断的后半段单独算一段，翻译时把前半段作为上下文） |
| GET | `/api/mybooks/{id}/figures/{页码-序号.png}` | 一页里图或表格的截图，`image/png`，浏览器缓存一天；文件名不合法、书或文件不存在返回 404 |
| DELETE | `/api/mybooks/{id}` | 删除书、文件、目录、页面、译文、高亮和生词清单；收藏夹里的内容保留（出处显示「原书已删除」） |
| POST | `/api/mybooks/{id}/marks` | `{kind: highlight, page_no, start, end, color, note, text}` 新增高亮；位置是这一页文字里的字符下标。收藏句子请走 `/api/collections/{id}/items` |
| PATCH | `/api/mybooks/{id}/marks/{mark_id}` | `{color?, note?}` 修改颜色或笔记 |
| DELETE | `/api/mybooks/{id}/marks/{mark_id}` | 删除一条标注；收藏句子的虚线标注被删除时，收藏夹里对应的内容一起删除 |
| PUT | `/api/mybooks/{id}/position` | `{page_no}` 保存阅读位置 |
| GET | `/api/mybooks/{id}/words` | 这本书的生词清单 |
| GET | `/api/collections` | 收藏夹列表（默认收藏夹排最前，其余新的在前），每条带 `item_count`；第一次调用时自动创建「默认收藏夹」 |
| POST | `/api/collections` | `{name}` 新建收藏夹，名称 1 到 40 个字符；重名或不合法返回 400 |
| DELETE | `/api/collections/{id}` | 删除收藏夹和里面的全部内容（对应的书里虚线标注一起删除）；默认收藏夹返回 400，不存在返回 404 |
| GET | `/api/collections/{id}/items` | 某个收藏夹的内容，新的在前；每条带 `book_exists`（原书是否还在） |
| POST | `/api/collections/{id}/items` | `{text, book_id, page_no, start, end, meaning?}` 收藏一条：`kind` 由后端按文字形状判定（单词、词组 2 到 6 个英文单词、其余句子），原句和释义由后端生成（单词优先用词库；翻译卡片传入 `meaning` 时不再调用模型）；返回 `already`（之前已收藏）。书或收藏夹不存在 404，文字不合法 400，模型不可用 503 且不保存 |
| DELETE | `/api/collections/items/{item_id}` | 删除一条收藏内容和它在书里的虚线标注；不存在返回 404 |
| POST | `/api/word/study` | `{word, book_id, phonetic?, pos?, meaning?, sentence?}` 把读书时选中的词加入背词；词库里没有时写入词库（来源 `reader`），没有带释义时先请模型补全 |
| GET | `/api/study-graph` | 个人学习图谱：返回 `nodes` 和 `edges`。节点有词（背过的词，且只带至少有一条连线的）、句子（收藏的句子）、笔记（带笔记的标注）三种；连线从句子或笔记指向词，`type` 为 `contains`（句子包含这个词）或 `mentions`（笔记提到这个词）。每次请求都按当前数据计算，不调用模型 |
| GET | `/api/vocab/locate/{word_id}` | 一个词在词库里的位置：`exam`（所属考试）、`offset`（排序在它前面的词数，和 `/api/books/{exam}/words` 的分页一致）和 `word`（释义和学习状态）；词不存在或不在任何考试里返回 404 |
| GET | `/api/vocab/graph` | 知识图谱用的全部单词：`books`（词书列表）和 `words`。每个词有 `id`、`head`、`meaning`、`books`（所属词书的编号列表，不属于任何词书时为 `["other"]`）和 `learned`（学过或正在学） |
| GET | `/api/vocab/relations?word_id=<词号>` | 一个词的词根词缀关系：`word`（词号和拼写）、`info`（这个词自己的派生、前缀、后缀、词源词根）、`links`（和它相连的词库里的词，分 `derive` 派生、`prefix` 同前缀、`root` 同词源词根三组，每条含 `id`、`head`、`via` 依据、`learned`）、`more`（每种类型还有多少个没有列出）。每种类型最多返回 30 条，按对方拼写排序；后缀只在 `info` 里列出，不连线。词号不存在时返回 404 |

读书功能的文件保存在仓库的 `data/books/` 下，数据库只存文件名。上传时立即检查：不是 PDF、超过 50 MB、设有打开密码、没有文字层（扫描版）的文件都会被拒绝；解析在后台线程里进行，一本 246 页的书大约需要十几秒。解析时会同时判断每一段的类型（正文、居中标题、图注、小字、图里的字），并把图和表格所在的区域按 200 dpi 截成图片，存在 `data/books/<书号>/<页码>-<序号>.png`，文件信息（页码、序号、插在第几段之前、宽高）以 JSON 存在 `book_page.blocks` 里。旧的书可以执行 `python3 english_buddy.py relayout <书号>` 补上这些信息：重新解析后逐页核对文字和原来完全一致才写入，不一致就不保存并列出页码。

整本书翻译的译文保存在 `book_translation` 表里（`book_id`、`page_no`、`para_no`、`zh`、`created_at`），按书、按页、按段落保存，页面原有的英文不变。翻译只在读书页点「翻译这本书」后开始，不自动进行，也不限时段：后台线程按顺序分批调用模型（每批最多约 1200 个英文词、不跨章节），要求模型返回与段落数相同的 JSON 数组，不合格时重试一次，仍不合格就停下并把状态记为出错；每批结果立即写库，所以停止、出错或服务重启后，再点一次就从没有译文的段落继续。「正在翻译」这个状态只记在服务内存里，服务重启后重新点按钮即可；进度从数据库里数出来。实际翻译第 2 本书（2256 段）大约用了半小时，中途遇到过一次模型调用失败：状态变为出错，已翻好的 461 段保留，重新点一次就接着翻完。

文章源在 `FEEDS` 里（BBC Business / Technology / Science、Guardian、Ars Technica、ScienceDaily），**只抓标题+正文，不存图片**。

### 模型功能的配置

两条 `/api/ai/` 路由调用 DeepSeek，调用代码只在 `llm.py` 里。

- **密钥**：先读环境变量 `DEEPSEEK_API_KEY`；没有时读仓库根目录的 `API（不上传github）/deepseek.txt`（内容是 `api:` 加上密钥，也可以只写密钥）。这个文件夹已在 `.gitignore` 里，不要把密钥写进代码、文档或提交。没有配置密钥时，两条路由返回状态码 503 和 `{"error": "model not configured"}`。
- **模型地址和型号**：环境变量 `DEEPSEEK_BASE_URL`（默认 `https://api.deepseek.com`）和 `DEEPSEEK_MODEL`（默认 `deepseek-flash`）。
- **出错方式**：模型出错或超时时返回 503 和 `{"error": "model unavailable"}`；请求体不合法（单词里有字母、撇号、连字符以外的字符，文字为空或超过 2000 个字符，操作名称不合法）时返回 500 和 `{"error": "bad request"}`，这时不请求模型。
- **缓存**：模型的答案保存在 `model_answer` 表里，按「请求类型 + 输入内容的指纹」区分；同样的请求直接返回已保存的答案，不再调用模型。更换模型型号后旧答案仍会命中；需要清空时删除这张表的内容即可。

---

## 6. 已知局限（别假装没有）

1. **未导入 ECDICT 时词库只有示例词** → 生词率不可信，推荐主要靠"覆盖率"起作用。导入后词表变全，推荐算法本身这次没有改。
2. **文章抓取受网络影响**：无外网时只跑种子文章；抓正文用的是正则+HTMLParser，对部分站点会带进导航文本。
3. **练习题量固定 3-4 道**，且没有难度分级（应该按 CEFR 或词频分层出题）。
4. **口语题只出题不打分**：录音、ASR、发音评测都没做，这是 AI 层的第一块。
5. **单用户**：`user_id` 写死为 1，表结构已经预留多用户。
6. 细节判断题的篡改质量不稳定（见 3.4）。

---

## 7. 往 AI 层升级：改哪几个函数

baseline 的价值就在于**每个 AI 接入点都已经有明确的函数位置**，替换时不动架构：

| 升级点 | 现在 | 改成 | 收益 |
|---|---|---|---|
| 文章生成 | 抓现成新闻 | LLM 按「你的行业 + 目标词表 + CEFR 等级」写一段定制短文（100% 词覆盖） | 覆盖率从 20-40% 拉到 80%+ |
| 题目生成 | 规则挖空/篡改 | LLM 出阅读理解选择题 + 解析，用 `build_exercises()` 的输出当参考答案做校验 | 题质与题量都上一个量级 |
| 难度判定 | 生词率阈值 | 用模型批注句法复杂度 + 学习者历史表现做动态 i+1 | 真正的人均适配 |
| 口语题 | 只出题 | ASR + 发音评测（音素级）+ 反馈绑定用户原句 | 从"看"变成"说" |
| 批改反馈 | 无 | 只报 1-2 个改进点（注意假说：一次只能注意一个点） | 反馈有效而非堆砌 |

改动集中在 `build_exercises()`、`score_article()`、`recommend()` 三个函数，接口不变。

---

## 8. 建议的下一步（按投入产出排序）

1. **在本机执行 ECDICT 导入**（半天）：词库页和今日新词会改用五个考试的真实词表。推荐阅读的选文逻辑还没改。
2. **文章源按行业分层**（1 天）：制造业/能源/政务各自配 3-5 个 RSS，兴趣匹配才有东西可匹配。
3. **加"每日复盘"页**（1 天）：当天学了几词、读了几篇、错了哪几道——留存靠这个。
4. **再上 LLM**：先只做「按词表生成定制短文」一件事，验证"覆盖率 80% 的文章是否真的更好读"。
