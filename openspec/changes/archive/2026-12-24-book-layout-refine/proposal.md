# Proposal: book-layout-refine（读书页的排版优化）

## Why

现在读书页的排版有几类问题，使用者希望改进，而且要检查整本书，不只修一处：

1. 跨页的段落被切成两段。例如第 80 页末尾停在「…find the "bliss point" for」，第 81 页从「each product—…」开始。
2. 图没有显示。第 84 页原书有一张折线图，页面上看不到。
3. 小字的图注被当成正文。第 84 页的「FIGURE 9: …」现在和正文一样大。
4. 小标题和它下面的内容分在两页：小标题孤零零留在上一页末尾。
5. 使用者补充的三点：标题要居中；图片按「把图所在区域从 PDF 截成图片」处理（包括用线条画的图和表格，不使用大模型）；原文里比正文小的文字（图注、脚注、表格、注释和索引）在读书页也要按比例缩小。

## What Changes

- 显示时把被分页切断的段落接成一段，中间只留一个很淡的页码标记。
- 解析时给每一段标记类型：正文 `body`、大标题 `title`、小标题 `heading`、图注 `caption`、小字 `small`、图里的字 `figure`（不单独显示，已经在截图里）。标题居中显示。
- 解析时把每一张图、每一块用线条或底色画的图和表格所在的区域从 PDF 截成 200 dpi 的 PNG 保存，读书页在原来的位置显示；很小的标志、很扁的装饰条、盖住整页的底纹不保存。
- 图注、脚注、表格、注释、索引等小字按正文约 0.75–0.8 倍的字号显示；图注居中并和图贴在一起。
- 小标题不再留在页面的最后：页面分隔线移到标题上方。
- 增加一条「重新排版」的命令 `python3 english_buddy.py relayout <书号>`，给已经上传的书补上类型标记和图，写入前逐页核对文字完全一致。

## Capabilities

- `book-reader`: 新增「跨页段落」「段落类型与字号」「书里的图和表格截图」的要求。

## Impact

- 后端：`app/db/`（`book_page` 增加可空的 `blocks` 列；没有新增图表，图的信息随 `blocks` 保存）、`app/english_buddy.py`（段落划分拆成可复用函数、判断类型、截图、`relayout` 命令）、`app/api.py`（新增图片文件接口 `GET /api/mybooks/{id}/figures/{文件名}`，接口数量从四十二个变为四十三个）、新增数据库迁移文件 `c5b2e7f9a1d4_add_book_page_blocks.py`。
- 前端：`prototype/book.html`、`prototype/styles.css`（`api.js` 不用改，页面接口直接返回 `blocks`）。
- 数据：图片保存在 `data/books/<书号>/` 下，不进仓库。
- 测试：`app/tests/test_api.py` 新增类型判断、截图位置、`relayout` 一致性和图片接口 404 的用例。
- 文档：`README.md`、`app/README.md`、`prototype/README.md`、`AGENTS.md`。

## 不做的事情

- 不改每一页保存的文字（原因见 design.md 的 D1）。
- 不使用大模型识别图片或排版，全部按 PDF 的字号、粗细、位置和线条判断。
- 不做逐句对照、不做翻译。
- 不重新排版时书的目录。
