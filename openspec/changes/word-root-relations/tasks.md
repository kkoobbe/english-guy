# Tasks

## 1. 数据获取和导入

- [x] 1.1 `app/db/`：新增表 `word_relation`（`word_id`、`kind`、`name`、`base_word_id`），新增清空和批量写入的函数
- [x] 1.2 `app/english_buddy.py`：新增命令 `fetch-roots <输出文件>`，按词库里的词分批查询 Wiktionary 的构词分类（前缀、后缀、词源词根），结果存成文件
- [x] 1.3 `app/english_buddy.py`：新增命令 `ingest-roots <MorphyNet 文件> <Wiktionary 文件>`，生成 `word_relation` 的内容：派生关系来自 MorphyNet（跳过屈折变化的后缀），前缀、后缀、词源词根来自 Wiktionary；只保留词库里的词
- [x] 1.4 测试：用临时文件测试导入（含重复导入结果不变、屈折变化被跳过、基词不在词库时 `base_word_id` 为空）

## 2. 查询和接口

- [x] 2.1 `app/db/queries.py`：新增只读查询，取一个词自己的关系，以及和它相连的词（派生、同前缀、同词源词根）
- [x] 2.2 `app/english_buddy.py`：组装返回内容，每种类型最多 30 条，超过时注明数量
- [x] 2.3 `app/api.py`：新增 `GET /api/vocab/relations?word_id=<词号>`；词号不存在时返回 404
- [x] 2.4 测试：有关系的词、没有任何关系的词、不存在的词号、超过 30 条时的返回内容

## 3. 前端

- [x] 3.1 `prototype/api.js`：新增读取关系的函数
- [x] 3.2 `prototype/stats.html`：点中一个词时读取关系并画线，三种类型样式不同；取消选中时清除连线；详情里列出关系、相连的词和「没有找到相关的词」的提示
- [x] 3.3 `prototype/stats.html`：在详情里点一个相连的词，改为选中那个词
- [x] 3.4 `prototype/stats.html` 和 `prototype/styles.css`：图例里说明三种连线；图谱下方注明数据来自 MorphyNet 和 Wiktionary

## 4. 文档

- [x] 4.1 `README.md`、`app/README.md`：写明两条命令的用法、两个数据来源和许可、派生数据按相同许可共享
- [x] 4.2 `prototype/README.md`：更新知识图谱关于连线的说明
- [x] 4.3 `AGENTS.md`：接口数量改为四十一个

## 5. 验证

- [x] 5.1 运行 `cd app && python3 -m pytest`
- [x] 5.2 在使用者自己的数据库上执行抓取和导入，记录 `word_relation` 的行数、有关系的词的数量、每种类型的连线数量
- [x] 5.3 在浏览器里检查：点中有关系的词时画线、取消选中后清线、顺着连线切换、没有任何关系时的提示、来源说明
- [x] 5.4 记录接口耗时和一万多个点时画线是否流畅
