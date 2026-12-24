# Tasks

## 1. 先检查整本书

- [x] 1.1 用脚本把这本书 246 页逐页列出：每页有几张图（大小、位置）、哪些行是小字、哪些行像标题；把结果整理成一份清单，交给使用者看
- [x] 1.2 根据清单确定判断规则和「多小的图算装饰」的比例，写回 design.md 的 D2、D3

## 2. 后端

- [x] 2.1 `app/db/`：页面表增加 `blocks` 列，新增迁移文件 `c5b2e7f9a1d4`；写入（`finish_book_parse`、`save_book_blocks`）和查询（`book_pages`、`book_page_texts`）
- [x] 2.2 `app/english_buddy.py`：把段落划分拆成 `_page_rows`/`_paragraphs`/`_para_text`（`clean_lines` 输出不变）；`_page_layout` 判断六种类型，`_figure_regions` 找图片和表格区域，`save_figure_files` 按 200 dpi 截图
- [x] 2.3 `app/english_buddy.py`：`relayout <书号>` 命令，带「页面文字前后一致」的逐页核对，不一致不保存
- [x] 2.4 `app/api.py`：页面接口返回 `blocks`；新增 `GET /api/mybooks/{id}/figures/{name}` 图片文件接口（共 43 个路由）

## 3. 前端

- [x] 3.1 `prototype/api.js`：不需要改，页面接口直接返回 `blocks`
- [x] 3.2 `prototype/book.html`、`prototype/styles.css`：跨页段落显示成一段，带淡页码标记；对照样式下也生效
- [x] 3.3 `prototype/book.html`、`prototype/styles.css`：标题居中（大标题/小标题两级）、图注居中小字、其余小字按 15px 显示；标题不留在页尾（分隔线移到标题上方）；图和图注贴在一起
- [x] 3.4 `prototype/book.html`：按 `before` 位置插入截图；对照样式下标题、图注和图横跨整行；导出 PDF 的打印视图同样处理并等待图片加载
- [x] 3.5 浏览器验证：第 80–81 页的段落接上（淡页码「81」）；第 84 页标题 `THE DOPAMINE SPIKE` 居中、上方有分隔线，下面是折线图截图和 14px 小字图注；标题下紧跟正文

## 4. 文档

- [x] 4.1 `README.md`、`app/README.md`：写明重新排版的命令、新的显示方式、新接口和 `blocks` 字段
- [x] 4.2 `prototype/README.md`：说明新的显示方式
- [x] 4.3 `AGENTS.md`：接口数量改为四十三个，命令清单加 `relayout`

## 5. 验证

- [x] 5.1 运行 `cd app && python3 -m pytest`：63 个全部通过（新增 2 个用例）
- [x] 5.2 在使用者自己的书上执行重新排版：244 页全部写入 `blocks`，42 张截图共约 3 MB；重新解析的文字与原库逐页一致（脚本核对无 mismatch）；25 条标注、13 个生词、阅读位置不变；图片接口 200，非法文件名和不存在的书返回 404
- [ ] 5.3 浏览器再检查：对照样式下的显示、导出 PDF 里图片和小字的效果（未验证）；测完把阅读位置恢复到使用者实际读的页
