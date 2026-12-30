# Tasks

## 1. 数据库

- [x] 1.1 在 `app/db/queries.py` 增加三个只读查询：背过的词（`user_word` 里状态不是 `new` 的词，带词号、单词和释义）、收藏的句子（`collection_item` 里 `kind` 为 `sentence` 的条目）、带笔记的标注（`note` 去掉首尾空白后不为空的 `book_highlight`）。只追加。
- [x] 1.2 在 `app/db/queries.py` 增加词库定位查询：按 `words_in_exam` 相同的排序，找出一个词所在的考试和它前面有几个词。
- [x] 1.3 在 `app/db/__init__.py` 导出新的查询函数。

## 2. 业务逻辑和接口

- [x] 2.1 在 `app/english_buddy.py` 增加 `study_graph()`：读取三种数据，按设计 D3 用 `tokenize` 和 `Lemmatizer` 找词，生成节点和连线，按 D1 去重，按 D4 组装返回内容。
- [x] 2.2 在 `app/english_buddy.py` 增加 `vocab_locate(word_id)`：返回考试、位置和词的详细信息；词不存在或不在任何考试里时返回 `None`。
- [x] 2.3 在 `app/api.py` 增加 `GET /api/study-graph` 和 `GET /api/vocab/locate/{word_id}`（后者不存在时返回 404）。只追加。

## 3. 测试

- [x] 3.1 图谱为空时返回空的节点和连线。
- [x] 3.2 收藏的句子里有背过的词时，产生句子节点、词节点和一条「包含」连线；没有背过的词不产生节点和连线。
- [x] 3.3 笔记里提到背过的词时产生「提到」连线；没有笔记的标注不产生节点。
- [x] 3.4 按原形匹配（sees 连到 see）、只匹配完整的单词（art 不连 start）、不区分大小写。
- [x] 3.5 修改笔记后连线跟着变化；删除收藏的句子或清空笔记后，节点和连线消失；同一句话收藏到两个收藏夹只有一个句子节点。
- [x] 3.6 删除书后，节点仍在，`book_exists` 为 false。
- [x] 3.7 定位接口：返回正确的考试和位置；词不存在返回 404。

## 4. 前端

- [x] 4.1 在 `prototype/api.js` 增加 `fetchStudyGraph` 和 `locateWord`。只追加。
- [x] 4.2 新增 `prototype/study-graph.html`：读取接口、力导向布局、节点和连线、筛选、搜索、点击高亮、详情面板、跳转和空状态提示（设计 D5、D6）。
- [x] 4.3 在 `prototype/vocab.html` 支持地址里的 `word` 参数：定位到那一页并打开这个词的详情浮层。
- [x] 4.4 在 `prototype/stats.html` 增加「学习图谱」入口，点击进入 `study-graph.html`；顶部导航和 `nav-active.js` 不改。（位置后来改为标签栏，见 7.4）
- [x] 4.5 在 `prototype/styles.css` 末尾追加图谱页的样式，含手机宽度。

## 5. 文档

- [x] 5.1 更新 `README.md`、`app/README.md`、`prototype/README.md`：接口数量改为三十九个，补充学习图谱的说明。
- [x] 5.2 更新 `AGENTS.md` 里的接口数量（这个文件由使用者自己维护是否提交）。

## 6. 整体检查

- [x] 6.1 运行 `cd app && python3 -m pytest`，全部通过。
- [x] 6.2 在浏览器里走一遍：打开图谱、筛选、搜索、点击节点、跳到词库、跳到书里、修改笔记后连线变化、删除书后显示「原书已删除」。
- [x] 6.3 记录 `GET /api/study-graph` 的耗时；如果明显偏慢，把词形表缓存在进程里并补一个测试。
- [x] 6.4 核对文档和代码一致，整理给使用者的提交命令。

## 7. 补充：返回按钮、入口位置、无限画布（设计 D6、D7、D8）

- [x] 7.1 新增 `prototype/canvas.js`：两个图谱共用的无限画布（拖空白处平移、滚轮和按钮缩放、拖动节点、「回到全图」）。
- [x] 7.2 `prototype/study-graph.html` 改用无限画布：固定高度，拖动节点时连线跟着移动，搜索结果和详情里的相连节点移到画面中央；地址里的 `sel` 参数让对应节点居中并选中。
- [x] 7.3 跳转链接带上 `from=study-graph&sel=<节点编号>`；`vocab.html` 和 `book.html` 在带来源参数时显示「返回学习图谱」（词库页因为单词详情浮层会盖住页面，浮层标题栏里也放了一个）。
- [x] 7.4 `prototype/stats.html`：去掉标题旁的入口，在标签栏「薄弱点分析」旁加跳转按钮（不带 `data-tab`）。
- [x] 7.5 `prototype/stats.html` 的知识图谱改用无限画布。
- [x] 7.6 `prototype/styles.css` 追加画布、控制按钮、标签栏跳转按钮的样式，替换图谱页原来的缩放样式。
- [x] 7.7 更新 `prototype/README.md` 里入口位置和画布操作的说明。
- [x] 7.8 运行 `cd app && python3 -m pytest`；在浏览器里检查两个图谱的平移、缩放、拖动节点、回到全图，以及跳转后返回并恢复选中。
