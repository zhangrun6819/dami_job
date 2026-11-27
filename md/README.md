# 大米求职

面向实习求职者的辅助工具，产品方向包括岗位匹配和面试准备。

## 项目简介

Phase 1 提供本地实习岗位工作台。开发者可查阅 [项目 Skill](../.agents/skills/dami-job/SKILL.md)。

## 核心功能

- 导入 BOSS 直聘导出的列表或详情 JSON/CSV，并补全已导入岗位。
- 拉取 Notion 通过 Ashby 发布的公开实习岗位。目前来源为美国岗位。
- 通过百炼批量评分、查看匹配理由与避坑提示、生成三句打招呼文案。
- 筛选岗位、打开原投递链接、记录或撤销已投递状态。

## 技术栈

Python 3.14、uv、FastAPI、SQLite、原生 HTML/CSS/JS。

## 本地运行

在项目根目录运行。服务启动时自动创建 `jobs.sqlite3`。

```powershell
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开工作台后导入 `app/sample-jobs.json`，或点击「拉取 Notion 实习」。也可以从同一目录运行导入命令。

```powershell
uv run python -m app.importer --file app/sample-jobs.json
uv run python -m app.importer --public
```

启用 AI 功能时，执行 `Copy-Item .env.example .env`，在 `.env` 填写 `DASHSCOPE_API_KEY`，然后重启服务。工作台可直接点击「AI 评分」和岗位行的「生成打招呼文案」。也可发送以下请求验证评分。

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/score
```

工作台位于 [127.0.0.1:8000](http://127.0.0.1:8000/)，接口文档位于 [FastAPI Swagger UI](http://127.0.0.1:8000/docs)。

## Render 公网演示

上传源码时保留 `app/`、`md/`、`pyproject.toml`、`uv.lock`、`.env.example` 和 `.gitignore`。`imports/` 是本地历史导入批次，和 `.env`、`jobs.sqlite3` 一样留在源码仓库之外。

在 Render 连接 GitHub 仓库，创建 Python 3 Web Service，选择 Free，根目录留空。使用以下配置。

| 设置 | 值 |
|---|---|
| Build Command | `uv sync --locked` |
| Start Command | `uv run --locked uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| 环境变量 | `DAMI_PUBLIC_DEMO=1` |
| Health Check Path | `/` |

公网模式在首次读取和缓存到期后查询腾讯招聘官网，内存缓存 15 分钟。页面「检查更新」会检查缓存是否到期，显示最近一次成功更新时间。数据从官网获取，岗位详情和投递入口由官网提供。

公网模式只开放浏览和筛选，使用临时内存缓存。导入、AI 评分、打招呼和投递记录可在本地模式使用。Render 免费实例空闲时会休眠，再次访问可能需要约一分钟唤醒。

## 项目进度入口

查看[当前阶段、待决策事项和下一步](PROGRESS.md)。
