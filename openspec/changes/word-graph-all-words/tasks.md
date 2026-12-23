# Tasks

## 1. 数据库

- [x] 1.1 在 `app/db/queries.py` 增加只读查询：全部单词的编号、拼写、释义、所属词书；以及使用者学过的词号。只追加。
- [x] 1.2 在 `app/db/__init__.py` 导出新的查询函数。

## 2. 业务逻辑和接口

- [x] 2.1 在 `app/english_buddy.py` 增加 `vocab_graph()`：组装词书列表和单词列表（含 `learned`）。
- [x] 2.2 在 `app/api.py` 增加 `GET /api/vocab/graph`。只追加。

## 3. 测试

- [x] 3.1 返回全部单词，每个词带编号、拼写、释义、所属词书，`learned` 默认为 false。
- [x] 3.2 学过的词 `learned` 为 true。

## 4. 前端

- [x] 4.1 在 `prototype/api.js` 增加 `fetchVocabGraph`。只追加。
- [x] 4.2 修改 `prototype/stats.html` 的知识图谱：读取新接口，按词书分组排布，去掉连线、关系筛选和演示数据；学过的词用强调色。
- [x] 4.3 在 `prototype/stats.html` 的知识图谱加搜索框和结果列表，点结果定位并选中；缩放小于 60% 时不显示文字。
- [x] 4.4 在 `prototype/styles.css` 追加或调整对应的样式。

## 5. 文档

- [x] 5.1 更新 `README.md`、`app/README.md`、`prototype/README.md`：接口数量改为四十个，知识图谱的说明改为全部词库和搜索。
- [x] 5.2 更新 `AGENTS.md` 里的接口数量。

## 6. 整体检查

- [x] 6.1 运行 `cd app && python3 -m pytest`，全部通过。
- [x] 6.2 在浏览器里检查：打开知识图谱、平移、缩放时文字的出现和隐藏、搜索英文和中文、定位并选中、点击节点看详情、拖动节点、回到全图。
- [x] 6.3 记录接口耗时和页面画出全部节点的时间；如果明显偏慢，调整画法并写进 design.md。
