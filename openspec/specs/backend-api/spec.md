# backend-api Specification

## Purpose

TBD - created by archiving change migrate-to-fastapi-and-wire-prototype. Update Purpose after archive.

## Requirements

### Requirement: HTTP 接口由 FastAPI 提供

后端接口 SHALL 由 `app/api.py` 中的 FastAPI 应用提供；`app/english_buddy.py` SHALL 只保留算法、导入和命令行入口，不再包含 HTTP 处理代码。

#### Scenario: 用原有命令启动

- **WHEN** 在 `app/` 目录下执行 `python3 english_buddy.py`
- **THEN** 服务在 `http://127.0.0.1:8777` 启动，并使用 uvicorn 运行 FastAPI 应用

### Requirement: 路由路径和返回内容保持不变

下列路由的路径、请求方法和返回的 JSON 结构 SHALL 与迁移前一致：`GET /api/state`、`GET /api/deck`、`POST /api/review`、`POST /api/profile`、`GET /api/article/{id}`、`POST /api/fetch`、`GET /api/fetch/status`，只有本变更明确说明的增补除外。出错时返回 `{"error": "..."}` 和原来的状态码（找不到为 404，其余为 500）。

`GET /api/article/{id}/exercises` 的返回内容在本变更中有变化，见下面的增补要求。`GET /api/articles` 每篇文章增加 `favorite` 字段，其余字段不变。

#### Scenario: 今日队列返回学习卡片

- **WHEN** 请求 `GET /api/deck`

- **THEN** 返回 `{"deck": [...], "count": N}`，`deck` 中每张卡片包含单词字段和 `state`

#### Scenario: 提交评分

- **WHEN** 以 `{"word_id": 1, "rating": 3}` 请求 `POST /api/review`

- **THEN** 返回 `next_due`、`interval`、`stability`，并且该词的学习状态已写入数据库

#### Scenario: 文章不存在

- **WHEN** 请求 `GET /api/article/999999`

- **THEN** 返回状态码 404 和 `{"error": "not found"}`

#### Scenario: 非法评分

- **WHEN** 以 `rating` 为 9 的请求体调用 `POST /api/review`

- **THEN** 评分按 4 处理并返回成功

### Requirement: 同一个地址提供原型页面

FastAPI 应用 SHALL 把 `prototype/` 目录作为静态文件提供，路径为 `/`。

#### Scenario: 打开首页

- **WHEN** 在浏览器打开 `http://127.0.0.1:8777/`
- **THEN** 显示原型的今日学习页

#### Scenario: 页面引用的脚本可访问

- **WHEN** 请求 `/api.js`、`/mock.js`、`/styles.css`、`/vocab.html`
- **THEN** 都返回对应的文件

### Requirement: 接口有自动化测试

仓库 SHALL 提供 pytest 测试，覆盖今日队列、评分、学习偏好、文章列表、文章正文和静态页面这些路由。

#### Scenario: 运行测试

- **WHEN** 在 `app/` 目录下执行 `python3 -m pytest`
- **THEN** 测试通过，并且不使用使用者的正式数据库文件

### Requirement: 练习题接口返回已保存的一套题

`GET /api/article/{id}/exercises` SHALL 返回当前用户在这篇文章上已保存的一套题：`{"set_id": N, "article": {...}, "target_words": [...], "exercises": [...]}`。`exercises` 是一个列表，每道题包含 `eid`、`type`（取值为 `cloze`、`tf`、`meaning`、`speaking`）、`title`、`stem`、`options`、`explain`，其中口语题没有 `options` 和 `explain`。返回内容不包含正确答案。文章不存在时返回 404。`POST /api/article/{id}/exercises` SHALL 为这篇文章生成并保存新的一套题，返回结构与 GET 相同。

#### Scenario: 请求练习题

- **WHEN** 请求 `GET /api/article/1/exercises`

- **THEN** 返回 `set_id` 和一个 `exercises` 列表，任何一道题里都没有 `answer` 字段

### Requirement: 提交答题的路由

`POST /api/exercise/answer` SHALL 接收 `{"set_id": N, "eid": "...", "answer": ...}`，返回 `{"correct": true/false, "answer": ..., "explain": "..."}`，并写入一条答题记录。

#### Scenario: 提交正确答案

- **WHEN** 以正确的选项请求 `POST /api/exercise/answer`

- **THEN** 返回 `{"correct": true, "answer": ..., "explain": ...}`

#### Scenario: 题目不存在

- **WHEN** 以不存在的 `eid` 请求 `POST /api/exercise/answer`

- **THEN** 返回状态码 404 和 `{"error": "not found"}`

### Requirement: 放回今日队列的路由

`POST /api/word/{word_id}/due-today` SHALL 把该词的到期时间改为今天，返回 `{"ok": true, "word_id": N}`。单词不存在时返回 404。

#### Scenario: 放回一个词

- **WHEN** 请求 `POST /api/word/5/due-today`

- **THEN** 返回 `{"ok": true, "word_id": 5}`，随后请求 `GET /api/deck` 时该词出现在复习词里

### Requirement: 查词路由

`GET /api/word/{form}` SHALL 按原形查找单词，返回 `{"found": true, "head": ..., "phonetic": ..., "pos": ..., "meaning": ..., "examples": [...]}`；词库里没有时返回 `{"found": false, "form": ...}`，不返回错误状态码。

#### Scenario: 查已收录的词

- **WHEN** 请求 `GET /api/word/factories`

- **THEN** 返回 `found` 为 `true`，`head` 为 `factory`，并带释义和例句

#### Scenario: 查未收录的词

- **WHEN** 请求 `GET /api/word/xyzzyq`

- **THEN** 返回 `{"found": false, "form": "xyzzyq"}`

### Requirement: 收藏、略过和再次推荐的路由

系统 SHALL 提供下列路由，成功时都返回 `{"ok": true}`：

- `POST /api/article/{id}/favorite`，请求体 `{"favorite": true/false}`
- `POST /api/articles/skip`，把当前推荐列表里未收藏的文章标记为已略过，返回 `{"ok": true, "skipped": N}`
- `POST /api/articles/restore`，取消全部已略过的标记，并触发一次抓取

#### Scenario: 收藏

- **WHEN** 以 `{"favorite": true}` 请求 `POST /api/article/1/favorite`

- **THEN** 返回 `{"ok": true}`，之后请求 `GET /api/articles` 时这篇文章的 `favorite` 为 `true`

#### Scenario: 文章不存在

- **WHEN** 请求 `POST /api/article/999999/favorite`

- **THEN** 返回状态码 404 和 `{"error": "not found"}`

### Requirement: 学习偏好里的文章来源比例

`GET /api/state` SHALL 返回 `gen_ratio`，取值为 0 到 100 的整数，表示 AI 生成文章所占的百分比，默认 50。`POST /api/profile` SHALL 接受可选的 `gen_ratio`，取值不在 0 到 100 的整数范围内时按 50 处理。

#### Scenario: 保存来源比例

- **WHEN** 以 `{"gen_ratio": 25}` 请求 `POST /api/profile`

- **THEN** 之后请求 `GET /api/state` 时 `gen_ratio` 为 25

#### Scenario: 非法的取值

- **WHEN** 以 `{"gen_ratio": 101}` 请求 `POST /api/profile`

- **THEN** 保存为 50

### Requirement: 新增路由有自动化测试

`app/tests/test_api.py` SHALL 覆盖本变更新增的每条路由和放回队列后的今日队列，并使用临时数据库。

#### Scenario: 运行测试

- **WHEN** 在 `app/` 下运行 `python3 -m pytest`

- **THEN** 全部测试通过

### Requirement: 解释单词的路由

`POST /api/ai/word` SHALL 接收 `{"word": "..."}`，请求模型解释一个词库里没有的词。成功时返回 `{"found": true, "head": ..., "phonetic": ..., "pos": ..., "meaning": ..., "example": ..., "source": "model"}`；模型判断它不是英文单词时返回 `{"found": false, "form": ...}`，不返回错误状态码。

#### Scenario: 解释单词

- **WHEN** 以 `{"word": "serendipity"}` 请求 `POST /api/ai/word`

- **THEN** 返回 `found` 为 `true`，带有释义和例句，`source` 为 `model`

#### Scenario: 不是英文单词

- **WHEN** 以 `{"word": "asdfghjkl"}` 请求 `POST /api/ai/word`，模型判断它不是单词

- **THEN** 返回 `{"found": false, "form": "asdfghjkl"}`

### Requirement: 处理选中文字的路由

`POST /api/ai/text` SHALL 接收 `{"action": "explain" | "translate" | "summarize", "text": "..."}`，请求模型处理一段选中的文字。成功时返回 `{"ok": true, "action": ..., "text": ..., "result": ...}`。

#### Scenario: 处理选中的文字

- **WHEN** 以 `{"action": "translate", "text": "Factories emit carbon dioxide."}` 请求 `POST /api/ai/text`

- **THEN** 返回 `ok` 为 `true`，`action` 为 `translate`，`result` 是中文译文

### Requirement: 模型路由的出错方式

两条模型路由出错时 SHALL 返回 `{"error": ...}`：没有配置密钥时返回状态码 503 和 `{"error": "model not configured"}`；模型出错或超时时返回状态码 503 和 `{"error": "model unavailable"}`；请求体不合法时返回状态码 500 和 `{"error": "bad request"}`，并且不向模型发出请求。

#### Scenario: 没有配置密钥

- **WHEN** 没有配置密钥，请求 `POST /api/ai/word`

- **THEN** 返回状态码 503 和 `{"error": "model not configured"}`

#### Scenario: 模型超时

- **WHEN** 请求 `POST /api/ai/text` 时模型超时

- **THEN** 返回状态码 503 和 `{"error": "model unavailable"}`

#### Scenario: 文字为空

- **WHEN** 以 `{"action": "translate", "text": ""}` 请求 `POST /api/ai/text`

- **THEN** 返回状态码 500 和 `{"error": "bad request"}`，不向模型发出请求

#### Scenario: 操作名称不合法

- **WHEN** 以 `{"action": "rewrite", "text": "hello"}` 请求 `POST /api/ai/text`

- **THEN** 返回状态码 500 和 `{"error": "bad request"}`，不向模型发出请求

#### Scenario: 单词不合法

- **WHEN** 以 `{"word": "not a word!"}` 请求 `POST /api/ai/word`

- **THEN** 返回状态码 500 和 `{"error": "bad request"}`，不向模型发出请求

#### Scenario: 文字过长

- **WHEN** 以超过 2000 个字符的 `text` 请求 `POST /api/ai/text`

- **THEN** 返回状态码 500 和 `{"error": "bad request"}`，不向模型发出请求

### Requirement: 模型接口有自动化测试

`app/tests/test_api.py` SHALL 覆盖两条模型路由的成功、未配置密钥、模型出错和请求体不合法的情况。测试 SHALL 用假的模型调用替代真实请求，不访问网络，不产生费用，并验证缓存命中时模型只被调用一次。

#### Scenario: 运行测试

- **WHEN** 在 `app/` 目录下执行 `python3 -m pytest`

- **THEN** 全部测试通过，测试过程中没有发出任何网络请求

### Requirement: 学习偏好里的背词难度

系统 SHALL 在学习偏好里保存「背词难度」，取值为 `hard`（难）、`medium`（中）、`easy`（易）之一，默认 `easy`。读取学习偏好时返回这个值；保存时可以只传背词难度，其他偏好保持原值。传入的值不在三个取值之内时，请求不保存任何内容，并按现有约定返回错误。

#### Scenario: 默认值
- **WHEN** 使用者从未设置过背词难度，读取学习偏好
- **THEN** 返回 `easy`

#### Scenario: 保存
- **WHEN** 使用者把背词难度保存为 `medium`
- **THEN** 之后读取学习偏好返回 `medium`，其他偏好不变

#### Scenario: 只修改难度
- **WHEN** 使用者只提交背词难度，不提交其他偏好
- **THEN** 其他偏好保持原值

#### Scenario: 取值不合法
- **WHEN** 提交的背词难度是 `impossible`
- **THEN** 请求返回错误，已保存的难度不变
