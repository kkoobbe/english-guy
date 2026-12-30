# 项目规则

每次开始工作前先读这个文件。

## 项目是什么

一个英语学习产品：根据用户每天背的单词和兴趣，推荐简短文章，再由 AI 出阅读、听力、口语题，并根据薄弱点调整后续学习计划。目前处于原型阶段。

## 目录结构

```
.
├── AGENTS.md                  本文件：项目规则
├── 维护规范.md                 开发流程、Git 提交、文档维护的详细规定
├── README.md                  项目介绍、运行方式、文档索引
├── 技术选型决策清单.md          所有技术选型的结论和理由，第 7 节是数据铁律
├── docs/                      项目文档
│   ├── 项目框架文档.md          产品目标、架构设计
│   └── research/              调研文档
├── openspec/                  每个功能的规范、方案和任务
│   ├── changes/               进行中的变更，每个变更一个文件夹
│   └── specs/                 已归档的功能规范
├── .agents/skills/            OpenSpec 的技能（提交到仓库）
├── prototype/                 Web 高保真原型（纯静态 HTML/CSS/JS，见 prototype/README.md）
├── data/books/                 上传的 PDF 书（自动创建，不进仓库）
├── requirements.txt            Python 依赖
├── app/
│   ├── english_buddy.py       应用：算法、推荐、出题、导入、PDF 解析和命令行入口（不写 SQL，不含 HTTP）
│   ├── api.py                 接口层（FastAPI）：四十六个 /api/ 路由，并提供 prototype/ 页面
│   ├── db/                    数据库层：表结构、连接配置、全部查询和写入
│   ├── tests/                 pytest 接口测试
│   └── README.md              原型的运行说明
```

## 写代码前必须遵守

1. **数据铁律**：见《技术选型决策清单.md》第 7 节，共 14 条。最重要的是：数据库操作只写在 `app/db/`，业务代码不写 SQL；不使用某一种数据库特有的语法。
2. **技术选型**：已定的选型见《技术选型决策清单.md》的总表，不要擅自更换。标为「待定」或「暂缓」的项，先问使用者再决定。
3. **数据库切换**：代码需要同时在 SQLite 和 Postgres 上可用。目前只在 SQLite 上测试过。

## 技术栈

| 部分 | 选型 |
|---|---|
| 语言 | Python 3.11+ |
| 数据库访问 | SQLAlchemy 2.x |
| 数据库 | SQLite，之后迁到 Postgres |
| 后端框架 | FastAPI |
| PDF 读取 | pdfplumber（取文字和位置）+ pypdf（读目录） |
| 前端 | Next.js，尚未开始；当前用 `prototype/` 下的纯静态页面 |

## 常用命令

```bash
# 安装依赖（只需一次）
python3 -m pip install -r requirements.txt

# 启动服务（默认端口 8777）：同时提供原型页面和 /api/ 接口
cd app && python3 english_buddy.py

# 导入 ECDICT 的 csv（考试标签在文件的 tag 字段里；可选的第二个参数是版本说明）
cd app && python3 english_buddy.py ingest ../data/exam-vocabulary.csv [版本说明]

# 导入知识图谱用的词根词缀关系（两个文件都不进仓库；第一步需要联网）
cd app && python3 english_buddy.py fetch-roots ../data/wiktionary-roots.json
cd app && python3 english_buddy.py ingest-roots ../data/eng.derivational.v1.tsv ../data/wiktionary-roots.json

# 给已经上传的书补上段落类型（标题、图注、小字）和图的截图（页面文字不变，可重复执行）
cd app && python3 english_buddy.py relayout <书号>

# 运行接口测试（使用临时数据库，不碰 app/english_buddy.db）
cd app && python3 -m pytest
```

## 工作流程

- **开始工作前先看进行中的变更**：`openspec/changes/` 下的每个文件夹（`archive/` 除外）就是一个还没做完的变更，看它的 `tasks.md` 就知道做到哪一步、下一步做什么。新对话接手时先看这里，再向使用者确认要做哪一个。
- **新功能或较大的修改**：使用 OpenSpec。先运行 `/openspec-propose` 写出提案、方案和任务，经使用者确认后再实现，最后归档。文件都放在 `openspec/changes/` 下。
- **做完就归档**：变更合并进 `main` 后，把它的规范并入 `openspec/specs/`，再把文件夹移到 `openspec/changes/archive/日期-名字`，不要留在 `openspec/changes/` 下。
- **小修改**（改错别字、修小问题、调整一行配置）：可以直接做，做完说明改了什么。
- **Git 由使用者自己操作**：助手只拉取仓库和查看仓库内容，不执行提交、合并、推送，也不创建或合并 Pull Request。助手改完代码后，要执行的命令写给使用者，并说明这次改动应该归为哪几次提交。
- **有不确定的地方先问**，不要自己替使用者做决定。

完整的流程、提交规则、改完代码后的检查、文档维护规则，见《维护规范.md》。

## 使用者自己提交和合并

```bash
cd /Users/zhoudashuai/English_guy
git status                 # 看改了哪些文件
git add <文件路径>          # 逐个加入要提交的文件，不要把压缩包、密钥文件夹等无关内容加进去
git commit -m "用中文写清楚这次做了什么"
git push                   # 推送当前分支，不直接推 main
```

推送后，在 GitHub 上点「Compare & pull request」创建 Pull Request，确认无误后再点「Merge pull request」合并。

## 沟通约定

- 使用中文回复和写文档。
- 汇报时先说结果，再说需要使用者决定的事项。
- 没有验证过的事情要明确标注「未验证」。
