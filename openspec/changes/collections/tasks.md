# Tasks

## 1. 数据库

- [x] 1.1 在 `app/db/models.py` 增加 `Collection` 和 `CollectionItem` 模型（字段见设计 D1），只追加。
- [x] 1.2 在 `app/db/queries.py` 增加查询函数：取或创建默认收藏夹、收藏夹列表（带数量）、新建、删除收藏夹及其内容、某个收藏夹的内容（带 `book_exists`）、查重复条目、写入条目和对应虚线标注、删除条目和对应标注。删除虚线标注时一并删除对应的收藏内容。
- [x] 1.3 在 `app/db/__init__.py` 导出新的查询函数。
- [x] 1.4 新增一个 Alembic 迁移文件：建两张表，判断表是否已存在，并按设计 D7 迁移原有的收藏句子。

## 2. 模型和业务逻辑

- [x] 2.1 在 `app/llm.py` 增加 `explain_phrase(text, sentence)`，返回 `{meaning, note}`。
- [x] 2.2 在 `app/english_buddy.py` 增加：判断收藏内容是单词、词组还是句子（词组为 2 到 6 个英文单词、不超过 60 个字符）；`save_collection_item(collection_id, form)`，按设计 D3 决定释义来源，模型调用放在事务之外。
- [x] 2.3 增加 `collection_list()`、`create_collection(name)`、`collection_items(collection_id)`、`delete_collection(collection_id)`、`delete_collection_item(item_id)`。
- [x] 2.4 在 `app/api.py` 增加六个接口，去掉 `GET /api/excerpts` 和对应的业务函数（设计 D5）。

## 3. 测试

- [x] 3.1 测试收藏夹列表：第一次调用时自动有「默认收藏夹」；新建的排在后面并带内容数量。
- [x] 3.2 测试新建：正常、重名 400、空名称 400、超过 40 个字符 400。
- [x] 3.3 测试收藏：单词带词库释义；词组调用模型（测试里替换 `llm.explain_phrase`）；句子不生成释义；同收藏夹重复内容返回 `already: true` 且只有一条；带 `meaning` 时不调用模型。
- [x] 3.4 测试错误情况：模型不可用 503，书不存在 404，收藏夹不存在 404，空白文字 400。
- [x] 3.5 测试句子收藏后书里有虚线标注，删除收藏内容后标注消失；反过来删除标注后收藏内容也消失。
- [x] 3.6 测试删除收藏夹：里面的内容一起删除；默认收藏夹不能删除（400）。
- [x] 3.7 测试删除书后收藏内容仍在，`book_exists` 为 false。
- [x] 3.8 把原来针对 `GET /api/excerpts` 的测试改为针对收藏夹接口的测试。

## 4. 前端

- [x] 4.1 在 `prototype/api.js` 增加收藏夹相关的六个调用函数，去掉 `fetchExcerpts`，其余只追加。
- [x] 4.2 在 `prototype/book.html` 把「收藏」改为弹出收藏夹选择框（上次使用的排最前、新建并收藏）；翻译卡片增加「收藏」按钮。
- [x] 4.3 新增 `prototype/collections.html`：收藏夹列表、内容列表、释义点击显示、回跳原文、删除内容和删除收藏夹。
- [x] 4.4 在 `prototype/articles.html` 把「收藏的句子」换成「我的收藏夹」入口。
- [x] 4.5 在 `prototype/styles.css` 末尾追加选择框和收藏夹页面的样式，含手机宽度。

## 5. 文档

- [x] 5.1 更新 `README.md`、`app/README.md`、`prototype/README.md`：接口数量改为三十七个，补充收藏夹的说明。
- [x] 5.2 更新 `AGENTS.md` 里的接口数量（这个文件由使用者自己维护是否提交）。

## 6. 整体检查

- [x] 6.1 运行 `cd app && python3 -m pytest`，全部通过。
- [x] 6.2 在浏览器里走一遍：新建收藏夹、收藏单词、词组、句子，从翻译卡片收藏，查看释义，回跳原文，删除内容，删除收藏夹，删除书后内容保留。
- [x] 6.3 核对文档和代码一致，整理给使用者的提交命令。
