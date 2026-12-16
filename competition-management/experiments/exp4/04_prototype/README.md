# 04 · 原型运行说明与源码快照

> 可运行工程位于 [`../../../app/`](../../../app/)；本目录为其定稿快照（对应标签 `v3` 后、`final` 前），
> 用于离线归档与交付比对。快照不包含 `.venv`、`node_modules`、`dist`、`data` 与缓存目录。

---

## 1. 快速启动

### 方式 A：Windows 一键启动

在 `competition-management/app/` 下双击 `start.bat`（会分别打开后端 8000 与前端 5173 窗口，并打开浏览器）：

```powershell
cd competition-management\app
start.bat
```

### 方式 B：手动启动（后端 + 前端）

后端：

```powershell
cd competition-management\app\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

前端：

```powershell
cd competition-management\app\frontend
pnpm install
pnpm dev
```

- 前端页面：<http://127.0.0.1:5173>（`vite.config.ts` 显式绑定 IPv4 `127.0.0.1`，`/api` 代理到 8000）
- 接口文档：<http://127.0.0.1:8000/docs>
- 首次启动自动建表并幂等写入种子数据（默认 SQLite `backend/data/mmcm.db` 与本地上传目录 `backend/data/uploads`）。

### 方式 C：Docker（可选，未在本机实跑）

```powershell
cd competition-management\app
docker compose up --build
```

本机无 Docker daemon，此路径未验证，首次使用可能需要小修；见“已知问题”。

---

## 2. 依赖与版本

| 类别 | 版本 / 依赖 |
|---|---|
| Python | ≥3.12，虚拟环境位于 `backend/.venv` |
| 后端框架 | FastAPI ≥0.115、SQLAlchemy 2.0 async、aiosqlite ≥0.20、Pydantic v2、Alembic ≥1.13、pypdf ≥5.0 |
| 测试 / 静态 | pytest ≥8.3、pytest-asyncio ≥0.24、ruff ≥0.6（dev 依赖） |
| Node / 包管理 | Node 22、pnpm 11（`package.json` 依赖另含 `@tanstack/react-query`、`dayjs`） |
| 前端 | React 18.3、Vite 5.4、TypeScript 5.6、Ant Design 5.21、react-router-dom 6.26 |
| 存储 / 队列 | 当前：SQLite + 本地文件 + `background_jobs` 表 worker；选型目标：PostgreSQL 16 + Redis 7 + MinIO + Celery（未接入） |

---

## 3. 默认账号（密码均为 `Passw0rd!`）

| 账号 | 角色 | 用途 |
|---|---|---|
| `admin@example.edu` | 赛事管理员 | 全流程管理、AI 预评级、汇总发布、审计 |
| `teacher@example.edu` | 指导教师 | 指导队伍、学校审核 |
| `judge@example.edu` | 评审专家 | 双盲评审任务与匿名材料 |
| `captain@example.edu` | 学生队长 | 建队、报名、上传提交 |
| `member@example.edu` | 学生队员 | 协作与查看 |

种子数据含三场演示赛事：报名开放赛、进行中实战演示赛、已分级评审演示赛（6 份作品覆盖 AI 分级分支，5 份专家评分，4 条复审触发记录）。

---

## 4. 快照内容

```
04_prototype/
├── README.md
├── start.bat / Dockerfile / docker-compose.yml / docker/
├── backend/
│   ├── app/            # FastAPI 应用（core/db/models/schemas/routers/services）
│   ├── tests/          # pytest 测试集（含新增 test_results_query_budget.py）
│   ├── scripts/        # 冷启动自检、worker、迁移、OCR 辅助脚本
│   ├── migrations/     # Alembic 基线迁移
│   ├── alembic.ini
│   ├── pyproject.toml
│   └── .env.example
└── frontend/
    ├── src/            # React 页面/组件/API 客户端（App.tsx 已启用路由懒加载）
    ├── index.html
    ├── package.json
    ├── tsconfig.json
    └── vite.config.ts
```

---

## 5. 已知问题

| 问题 | 说明 | 处理 |
|---|---|---|
| 单机部署形态差异（PC-10） | SQLite + 本地存储 + `background_jobs` worker 替代 PostgreSQL + Redis + MinIO + Celery | 同一套架构的可单机运行形态；生产目标不变，已有存储/数据库抽象 |
| Docker 路径未实跑 | 本机无 Docker daemon，`docker compose up` 未验证 | 优先使用 `start.bat` 或手动启动 |
| 前端主入口仍较大 | OP-02 已拆分为按路由懒加载多 chunk，主入口 833.94 kB，AntD 公共依赖集中 | 后续可按需引入组件或进一步拆公共依赖 |
| 历史开发库结构落后 | 旧 `data/mmcm.db` 可能缺新增列 | 使用 `scripts/migrate.py upgrade head` 或 `scripts/repair_schema.py` |
| Windows 编码 | 启动脚本使用 `chcp 65001`；中文路径/终端需 UTF-8 | 使用 `start.bat` 或 PowerShell 7 |
