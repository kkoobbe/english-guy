# Proposal: word-root-relations（知识图谱的词根词缀关系）

## Why

知识图谱现在只有词库里的全部单词，词与词之间没有连线。使用者希望按词根词缀把单词关联起来，方便成串地记（例如 sense 和 sensor 都带着同一个基词，interrupt 和 interact 都带着前缀 inter-）。

选用的数据是 MorphyNet（派生关系）和 Wiktionary 的构词分类（前缀、后缀、词源词根）。两者都允许商用，但都不能把拉丁借词拆成词根加词缀：import、predict 这类词拆不出来。这一点是已知短板，方案按现有数据能做到的范围来设计。

## What Changes

- 新增两条命令：从 Wiktionary 抓取构词分类，以及把两个来源的关系导入数据库。
- 数据库新增一张表，保存每个词的派生关系、前缀和词源词根。
- 新增接口 `GET /api/vocab/relations`，返回一个词的关系。
- 知识图谱里点中一个词时，显示它和词库里其他词的连线：派生关系（同一个基词或互为派生）、同前缀、同词源词根。点空白处取消选中后连线消失。
- 右侧详情里列出这个词的派生关系、前缀、后缀和词源词根。
- 页面和文档里注明数据来源。

## Capabilities

- `word-graph`: 从「不显示连线」改为「点中一个词时显示它的词根词缀关系」。

## Impact

- 后端：`app/db/`（新表、写入和查询）、`app/english_buddy.py`（两条命令和组装返回内容）、`app/api.py`（新增一个接口，接口数量变为四十一个）、`app/tests/test_api.py`。
- 前端：`prototype/api.js`、`prototype/stats.html`、`prototype/styles.css`。
- 文档：`README.md`、`app/README.md`、`prototype/README.md`、`AGENTS.md` 的接口数量。

## 不做的事情

- 不用 MorphoLex-en（许可禁止商用，使用者已决定不用）。
- 不显示词根和词缀的中文意思：两个数据来源都没有提供。怎么补这件事另行决定。
- 不调用大模型。
- 不按后缀连线（带 -tion、-able 这类后缀的词太多，连成一片没有意义），后缀只在详情里列出。
