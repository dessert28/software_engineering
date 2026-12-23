# 数学建模比赛管理系统 · 初版

> MVP v0.1 ｜ 纯 Python 后端 + React 前端 ｜ 覆盖赛事主链路

---

## 这是什么

按 [功能需求 FR-001～FR-028](../../docs/functional-requirements.md) 的 **P0 范围**搭出来的第一版可运行系统。目标不是做完所有需求，而是把主链路跑通：

```
管理员建赛事 → 配置时间节点 → 发布
   → 队伍报名 → 管理员审核资格
   → 队长提交作品（版本管理）
   → 管理员分配评审任务 → 专家匿名打分
   → 管理员汇总成绩 → 发布结果
```

这条链路已在真实 HTTP 请求下逐段验证通过（见文末「验证记录」）。

---

## 目录结构

```
app/
├── README.md               # 本文件
├── docker-compose.yml      # 一键起 api + web 两容器（可选）
├── Dockerfile              # 一个镜像两个角色，多阶段构建
├── docker/
│   ├── entrypoint.sh       # 按 command 切换 api / web
│   └── nginx.conf          # SPA 回落 + /api 反代
├── backend/
│   ├── pyproject.toml
│   ├── .env.example
│   ├── app/
│   │   ├── main.py         # FastAPI 应用入口
│   │   ├── core/           # 配置、安全、依赖注入
│   │   ├── db/             # 引擎、会话、种子数据
│   │   ├── models/         # SQLAlchemy 模型（30+ 张业务表）
│   │   ├── schemas/        # Pydantic v2 模型
│   │   ├── routers/        # 按业务域分路由（17 个）
│   │   └── services/       # 业务规则（生命周期、存储、审计）
│   ├── scripts/
│   │   └── cold_start_check.py   # 冷启动自检
│   └── tests/              # pytest：规则单测 + 全链路集成测试
└── frontend/
    ├── package.json
    └── src/
        ├── api/client.ts   # 唯一碰 fetch 的地方
        ├── components/     # 布局与登录态
        ├── lib/labels.ts   # 枚举中文映射
        └── pages/          # 17 个页面
```

---

## 快速开始

### 后端

```powershell
cd app\backend
.\.venv\Scripts\Activate.ps1
pip install -e .
uvicorn app.main:app --reload --port 8000
```

打开 <http://127.0.0.1:8000/docs> 看接口文档。

首次启动会自动建表并写入种子数据（3 个账号、1 个示例赛事、1 套评分细则）。
数据库文件与上传目录会在启动时自动创建到 `backend/data/`，不需要手工建目录。

**默认账号**（密码都是 `Passw0rd!`）：

| 账号 | 角色 |
|---|---|
| `admin@example.edu` | 赛事管理员 |
| `teacher@example.edu` | 指导教师 |
| `judge@example.edu` | 评审专家 |

**学生自助注册**：登录页点「学生注册」（或访问 `/register`），填写姓名、邮箱、学校即可注册并自动登录。`CAPTAIN` / `MEMBER` 只是学生账号的两种历史角色值，均视为学生账号；赛事内的队长/队员身份由 `TeamMember.role_in_team` 决定，同一学生可在不同赛事中创建队伍当队长，或加入他人队伍当队员。管理员、指导教师、评审专家不开放自助注册，仍由平台管理员创建。

**预置的演示赛事**（种子数据，幂等写入）：

| 赛事 | 状态 | 用来演示什么 |
|---|---|---|
| 2026 年浙江树人学院数学建模竞赛 | 报名开放 | 建队、报名、资格审核 |
| 2026 数学建模实战演示赛（竞赛进行中） | 进行中 | 赛题与附件下载、作品上传与版本管理 |
| 2026 数学建模校赛评审演示（AI 已分级） | 评审中 | **AI 预评级的结果**：6 份作品全部评级成功、每篇都有参考分——按 11 项标准（4 个一级指标）启发式 67.12 / 61.05 / 49.47 / 47.71（PDF 待 OCR 走 L1 兜底）/ 38.38 / 37.05，本机 `qwen3:8b` 83.75（良好）/ 49.0 / 47.71（L1 兜底）/ 30.14 / 27.74 / 0.0；5 份已由两位专家打分，复审队列里已有 `AWARD_BOUNDARY`、`SCORE_GAP`、`RISK_CONFIRMED` 四条触发记录 |

用 `judge@example.edu` 登录看专家端（只见风险提示，不见 AI 分数），用 `admin@example.edu` 登录后在「AI 预评级」页选择**论文库评级赛事**（2027 年起 5 类，如 `2027年浙江树人学院校预赛6月`）查看/发起该赛事全部论文的评级结果；赛事中心的推荐赛事只负责报名、不参与评级。

### 前端

```powershell
cd app\frontend
pnpm install
pnpm dev
```

打开 <http://127.0.0.1:5173>。前端开发服务器已配置代理，`/api` 转发到 `http://127.0.0.1:8000`。

### 用 Docker 一键起（可选）

```powershell
cd app
docker compose up --build
```

- 前端 <http://127.0.0.1:5173>
- 接口文档 <http://127.0.0.1:8000/docs>

镜像只有一个（`mmcm-app:0.1.0`），用 `command` 区分角色：`api` 跑 uvicorn，`web` 跑 nginx 托管前端并反代 `/api`。数据库和上传文件挂在 `mmcm-data` 卷上，容器重建不丢数据。

暂不引入 Redis / Celery / MinIO —— 初版没有异步任务和对象存储依赖，加进去只增加启动负担。

### 冷启动自检

怀疑「换台机器跑不起来」时，跑这个脚本（它会自己造临时目录，不碰你的开发库）：

```powershell
cd app\backend
.\.venv\Scripts\python.exe scripts\cold_start_check.py
```

脚本会验证：嵌套目录自动创建 → 建表 → 写种子 → 真实 HTTP 登录 → 查赛事 → 读评分细则。

### 页面

| 页面 | 路径 | 谁能看 |
|---|---|---|
| 赛事列表 | `/competitions` | 所有登录用户 |
| 赛事详情 | `/competitions/:id` | 所有；状态迁移/审核/成绩按钮仅管理员 |
| 我的队伍 | `/my-team` | 队长、队员、指导教师 |
| 评审任务 | `/judge` | 评审专家、管理员 |
| 成绩查询 | `/results` | 所有；管理员额外可见草稿成绩 |
| 审计日志 | `/audit` | 仅管理员 |

---

## 接口总览

当前实际为 **18 个路由模块、117 条路径、137 个操作**（按 `/openapi.json` 实测）。初版模块表如下，另已新增 `users`（账号管理与改密）、`rule_profiles`（规则档案版本）、`ocr`（OCR 队列）、`jobs`（后台任务）及 P1/P2 模块：

| 模块 | 前缀 | 端点数 | 职责 |
|---|---|---|---|
| `auth` | `/api/auth` | 2 | 登录、当前用户 |
| `competitions` | `/api/competitions` | 9 | 赛事 CRUD、状态迁移、公告、题目 |
| `teams` | `/api/teams` | 4 | 建队、加成员、报名、报名审核 |
| `submissions` | `/api/submissions` | 5 | 提交单、版本上传、正式提交、撤回 |
| `reviews` | `/api/reviews` `/api/judges` | 7 | 专家管理、任务分配、匿名材料、打分、进度 |
| `results` | `/api/competitions/{id}/results` | 5 | 汇总、发布、查询 |
| `audit` | `/api/audit` | 1 | 审计日志查询 |

另有 3 个元数据端点：`/api/health`、`/api/meta/lifecycle`、`/api/meta/rubric`。

按 OpenAPI 实测：**33 条路径、40 个操作**（部分路径同时挂 GET/POST，故操作数多于端点数）。

---

## 技术选型落地情况

| 层 | [选型文档](../../docs/tech-stack/tech-stack-python.md) 写的 | 初版实际用的 | 为什么 |
|---|---|---|---|
| Web 框架 | FastAPI | FastAPI | ✅ 一致 |
| ORM | SQLAlchemy 2.0 async | SQLAlchemy 2.0 async | ✅ 一致 |
| 数据库 | PostgreSQL 16 | **SQLite（aiosqlite）** | 初版免装数据库，换 PG 只改 `DATABASE_URL` |
| 缓存/队列 | Redis 7 + Celery | 暂未接入 | 初版无异步任务，评审同步执行 |
| 对象存储 | MinIO | **本地文件系统** | 存储层已抽象成 `StorageBackend`，换 MinIO 只实现一个类 |
| 前端 | React 18 + Vite + TS + AntD 5 | 一致 | ✅ |
| 认证 | JWT | JWT（HS256） | ✅ |

**结论**：初版是「同一套架构的可单机运行形态」。所有为生产准备的抽象（存储后端、数据库 URL、会话管理）都已就位，替换基础设施不需要改业务代码。

---

## 已实现的范围

### P0 已完成

| 功能 | FR | 接口 |
|---|---|---|
| 用户登录与角色鉴权 | — | `POST /api/auth/login` |
| 创建/编辑赛事 | FR-001 | `POST/PATCH /api/competitions` |
| 赛事生命周期状态机 | FR-002 | `POST /api/competitions/{id}/transition` |
| 配置时间节点 | FR-003 | 赛事对象内嵌时间字段 |
| 发布题目与公告 | FR-004 | `POST /api/competitions/{id}/announcements` |
| 队伍注册 | FR-006 | `POST /api/teams` |
| 成员与教师绑定 | FR-007 | `POST /api/teams/{id}/members` |
| 报名资格审核 | FR-008 | `POST /api/enrollments/{id}/review` |
| 作品上传（版本化） | FR-009/010 | `POST /api/submissions/{id}/versions` |
| 提交与截止锁定 | FR-011 | `POST /api/submissions/{id}/submit` |
| 专家管理与回避 | FR-012 | `POST /api/review-tasks` 内置同校回避 |
| 评审任务分配 | FR-013 | `POST /api/review-tasks` |
| 匿名材料 | FR-014 | `GET /api/review-tasks/{id}/material` |
| 评分提交 | FR-015 | `POST /api/review-tasks/{id}/score` |
| 进度看板 | FR-016 | `GET /api/competitions/{id}/review-progress` |
| 成绩汇总 | FR-019 | `POST /api/competitions/{id}/results/calculate` |
| 结果发布 | FR-020 | `POST /api/competitions/{id}/results/publish` |
| 结果查看 | FR-021 | `GET /api/competitions/{id}/results`（已发布结果附带匿名专家评语，草稿不返回） |
| 审计日志 | FR-024 | `GET /api/audit` + 各写操作自动留痕 |

### P1/P2 已补齐（本轮补全）

| 功能 | FR | 说明 |
|---|---|---|
| 通知中心 + 定时发送 + 外部通道 | FR-005 | 一对一/按角色广播；`EMAIL` 走 SMTP、`WEBHOOK` 走可配置网关；`scheduled_at` 未来时间置 `PENDING`，到期由 API 进程后台任务（`NOTIFICATION_DISPATCH_INTERVAL_SECONDS`，默认 15s）自动派发，并保留 `/notifications/dispatch` 与收件箱惰性触发；失败记录 `attempts/last_error` 并支持 `/notifications/{id}/retry` |
| 文档解析与 OCR 队列 | FR-009 | 上传版本时提取纯文本/DOCX（zip+XML）/PDF（pypdf）正文并回写 `parse_status/parse_method/parsed_text`；扫描件或旧版 `.doc` 进入 `ocr_tasks` 并自动入队后台 OCR；管理员仍可人工回填/失败/重试 |
| 真实 OCR 引擎 | FR-009 | 可切换 OCR 引擎：Windows 内置 OCR（`win_ocr`，PowerShell+WinRT 内存流识别 PDF/图片）、RapidOCR（`pip install -e ".[ocr]"`）、Tesseract、HTTP OCR 服务；`OCR_ENGINE=auto` 自动探测 |
| 持久化后台任务队列 | — | `background_jobs` 表 + `services/jobs.py`（原子抢占、重试指数退避、最终失败回调、任务 API `/jobs`）与 `scripts/worker.py` 常驻 worker；上传扫描件/OCR 重试自动入队 `OCR_EXTRACT` 并在 worker 中回填版本正文 |
| 列表分页与搜索 | FR-001～FR-028 | 赛事/队伍/报名/提交/评审任务/通知/申诉/导出/归档/审计支持 `q`、`limit`、`offset`（及状态筛选），保持返回数组兼容既有前端 |
| Alembic 数据库迁移 | FR-002 | `alembic.ini` + `migrations/` 基线迁移覆盖全部表；`AUTO_MIGRATE=true` 时启动执行 `upgrade head`；`scripts/migrate.py` 与 `alembic` CLI 可用 |
| 申诉与复核 | FR-022/023 | 申诉窗口时间校验、证据附件上传/下载、终局裁决（ACCEPTED/REJECTED/WITHDRAWN 不可二次改判）、裁决通知 |
| 评审异常与复核 | FR-017/018 | 替换/延期/人工处理；复核结论 `revised_total` 已进入成绩汇总（不改原始评分），汇总产生 `ResultRevision` 修订历史 |
| 导出与归档 | FR-025 | 归档写入真实 JSON 快照到存储并提供管理员下载；导出 CSV/JSON |
| 统计 | FR-026 | 赛事统计（管理员/教师范围）与平台概览，新增按专家维度评审进度 |
| 协作与版本复审 | FR-027/028 | 队内协作备注、版本复审问题闭环 |
| 账号与规则配置 | FR-003/007 | `/users` 管理员创建教师/管理员/评审账号、停用、个人资料与改密；`/rule-profiles` 版本化评分维度/汇总策略/AI 阈值并绑定赛事；时间窗顺序校验 |
| 流程补全 | FR-007/008/011 | 队伍改名、移除成员、转让队长；`NEEDS_INFO` 补充材料后重新提交报名；管理员逾期/窗口外特批提交（必填原因并审计） |
| 暂停与时间推进 | FR-002/003 | `POST /competitions/{id}/pause|resume` 暂停/恢复（暂停期间禁止迁移、报名、上传、评审）；`POST /competitions/auto-advance` 按时间节点自动推进到期状态；`POST /competitions/{id}/review-reminders` 向逾期/待办专家发送提醒 |
| 公告可见范围 | FR-004 | `visible_to` 支持 `ALL`、角色代码、`STUDENT/PARTICIPANTS` 组合；列表按角色过滤，自动通知也只发给目标人群 |
| 成绩发布闭环 | FR-019/020/022 | 发布自动推进到 `RESULT_PUBLISHED`、防止重复发布；新增成绩撤下接口；APPEAL `ACCEPTED` 自动撤下原成绩并通知，可在 `RESULT_PUBLISHED/APPEAL` 阶段重新汇总发布 |
| 提交与版本补全 | FR-009/010/011 | 上传新增声明 MIME 类型校验；新增版本回退 `activate` 接口（自动作废旧校审）；进入 `SUBMISSION_CLOSED` 自动锁定已提交作品为 `LOCKED` |
| 评审异常/复核通知 | FR-017/018 | 异常替换/延期通知对应专家；复核结论通知原专家与参赛队 |
| 账号安全 | FR-024/NFR | 登录返回 `refresh_token` 并支持轮换（旧令牌复用即失效）；`POST /auth/logout` 吊销访问令牌 jti 与刷新令牌；登录失败次数限流 429 + Retry-After；注册/改密/创建账号强制密码复杂度 |
| 队伍能力补全 | FR-006/007 | `POST /teams/join` 凭邀请码加入队伍（校验报名期/人数上限/重复）；指导教师添加后需本人 `confirm-advisor` 确认绑定并通知队长 |
| 导出与归档恢复 | FR-025 | `data_kind=ALL + export_format=ZIP` 生成含 6 类 CSV + manifest.json 的 ZIP 归档包；`archive/{id}/restore` 从快照恢复为新的草稿赛事副本（队伍/成员/报名/提交/版本/任务/评分/成绩/申诉映射重建） |
| 统计增强 | FR-026 | 赛事统计支持 `start_at/end_at` 时间范围过滤，新增成绩分段分布 `score_distribution` 与按学校分布 `by_school` |
| CI | — | 新增 `.github/workflows/ci.yml`：后端 pytest + ruff、前端 tsc + vite build |

---

## 三条不可动摇的纪律

这三条写在 [技术选型第 9 章](../../docs/tech-stack/tech-stack-python.md)，初版代码里逐条落实：

### 1. 全 async

所有路由 `async def`，所有数据库调用 `await`。没有一处 `def` 路由，没有一处同步 ORM 调用。

### 2. AI 不进加权

AI 预评级已接入，但**只做路由器，不做评委**。预评级结果写进 `ai_review_records`，`authority` 恒为 `ADVISORY`；人工评审分写 `ScoreRecord(authority=HUMAN)`，`aggregate_scores()` 显式排除 `ADVISORY`，所以 AI 分数永远不进最终加权。

实现路径（`app/services/ai.py` + `app/routers/ai_assessments.py`）：

- **评级标准（按课程提供的《数学建模论文评级》脚本整理，`app/services/ai_rubric.py`，提示词版本 `v2`）**：4 个一级指标 = 逻辑严密性 22%（逻辑连接词密度 40% + 无矛盾性 60%）、方法合理性 24%（方法选择恰当性 45% + 替代方法对比 25% + 参数合理性 30%）、模型创新性 22%（新方法引用率 25% + 改进点数量 35% + 组合创新性 40%）、结果有效性 32%（模型验证完整性 40% + 误差精度指标 25% + 结果可复现性 35%）；综合等级 优秀 ≥90 / 良好 ≥80 / 中等 ≥70 / 及格 ≥60 / 不及格 <60。另按 `题三.py` 计算 **AI 辅助痕迹指数 A**（模板化 0.20 / 句式均匀度 0.15 / 泛化表达 0.25 / 证据不足 0.20 / 模型结果脱节 0.20，低/中等/较高/高风险辅助）与 **逻辑断层指数 D**（数据 0.25 / 模型 0.30 / 结果解释 0.25 / 策略建议 0.20，低/中等/高断层）。人工评审分数仍用原 3 维评分细则，AI 预评级单独按此标准折算，互不影响。
- **单篇即时试评接口**：`POST /api/ai/quick-assess` 可上传单篇 PDF/DOCX/DOC/MD/TXT 即时按 11 项指标标准评级（不落库，正文不可提取或模型失败时按 L1 规则兜底给分）；管理端当前统一通过论文库评级赛事窗口上传并批量评级（见 2.1）。
- **两级评估 + 每篇都有评级结果**：L1 用纯规则提取章节齐备度、图表数、公式数、页数等轻量特征并标注风险；**所有已提交作品**都进入 L2 结构化深评（不再按风险标记或字数跳过），且**作品正式提交（含管理员特批提交）时自动触发预评级**，无需管理员手点。正文暂不可提取（扫描件待 OCR 等）、模型调用/校验失败或预算用尽时，按 L1 规则兜底给出参考分（低置信度、`evaluation_level=L1`、`level_reason` 注明原因，非模型结论），保证任意提交的论文都有参考分。provider 可插拔：默认 `heuristic` 为离线启发式；`AI_PROVIDER=ollama` 走本机 Ollama 模型（默认 `qwen3:8b`，无需 API Key、断网可跑）；`AI_PROVIDER=openai_compatible` 走任意 OpenAI 兼容端点。
- **大模型接入（Ollama）**：L2 以 `format=json` + `think=false` 调本机 `/api/chat`，提示词把维度键、权重、L1 风险码与输出契约写死；模型返回统一经过「剥离思考链/代码围栏 → Pydantic 强校验 → 维度键归一（大小写/中文标签）→ 证据落地（quote 必须逐字出现在正文，编造引用替换为真实片段）→ 风险标记合并（L1 ∪ 模型合法新增）」，任一环节不通过则不采信模型结论、降级为 L1 规则兜底参考分并记录 `error_message`。`model_id` 自动记为 `ollama:<模型名>` 并进入幂等键与留档，不同模型的评估结果各自留档、互不覆盖；管理端「AI 预评级」页顶部展示当前模型与在线状态，结果表新增「AI 模型」列，`GET /api/ai/status` 返回 provider / model_id / 已安装模型。种子演示数据固定使用启发式，避免每次启动都调用真实模型。
- **强校验与降级**：L2 输出必须过 Pydantic（每条维度分至少一段原文证据）；校验失败或模型不可用时按 L1 规则兜底给分（仍保留 L1 特征与风险标记，模型失败原因写 `error_message`，人工流程照常）。PDF 待 OCR / 解析失败时标 `OCR_REQUIRED` 并按 L1 规则兜底给参考分；OCR 回填正文后重新评估会生成 L2 新留档。
- **幂等**：`(version_id, model_id, prompt_version, input_hash)` 唯一键保证同一输入只评估一次；L2 模型成功与「正文不可提取的规则兜底」为终态直接复用，模型失败的 L1 兜底与历史 `SKIPPED` 记录重跑时原地升级；阈值版本来自 `rule_profile.ai_thresholds`，改动即视为新输入。
- **防锚定**：专家端 `GET /api/review-tasks/{id}/ai-risk-flags` 只返回风险标记清单，不返回 AI 分数或置信度。
- **确定性分流**：`evaluate_escalations()` 按 `SCORE_GAP / AI_HUMAN_GAP / LOW_CONFIDENCE / RISK_CONFIRMED / AWARD_BOUNDARY` 五条规则产生 `review_escalations` 留档，阈值可版本化，判定不交给模型。

#### 启用本机 Ollama 模型（可选）

```powershell
# 1) 确认本机 Ollama 已启动且已拉取模型
ollama pull qwen3:8b
ollama serve

# 2) 在 app/backend/.env 写入（.env 已被 .gitignore 忽略，不会入库）
AI_PROVIDER=ollama
AI_OLLAMA_BASE_URL=http://127.0.0.1:11434
AI_OLLAMA_MODEL=qwen3:8b
```

模型名可换成 `ollama list` 里的任意生成模型（如 `deepseek-r1:7b`）；超时、上下文长度、送模正文上限见 `.env.example` 的 `AI_OLLAMA_*` 配置。重启后端后打开「AI 预评级」页，顶部会显示当前模型与在线状态，选择论文库评级赛事后点「发起 AI 预评级（本赛事全部论文）」即由该模型给出参考分、置信度与证据。

### 2.1 论文库：赛事论文分类收集 + 同赛事批量评级

按「论文提交到对应赛事 → 同一赛事全部论文一起评级 → 给出每篇论文结果」设计的独立论文库（`app/services/paper_library.py` + `app/routers/paper_library.py` + 前端「论文库与批量评级」页，仅管理员）：

- **赛事分类（从 2027 年起）**：每年自动生成 5 类赛事档案，名称固定为 **浙江树人学院校预赛6月、浙江树人学院校决赛6月、数模国赛9月、数模国赛决赛10月、数模美赛1月**；展示标题如 `2027年浙江树人学院校预赛6月`。默认生成 2027–2031 年共 25 场，可用 `.env` 的 `PAPER_LIBRARY_START_YEAR` / `PAPER_LIBRARY_END_YEAR` 调整，种子幂等补齐。
- **数据库（3 张表，Alembic 迁移 `8c2f4a6b9d10`）**：`paper_library_events`（赛事档案）、`paper_library_papers`（论文：标题、原文件、md5、解析状态/正文、上传人，`(event_id, md5)` 同赛事去重）、`paper_library_assessments`（评级结果：总分、等级、4 个一级指标与 11 个二级指标证据、AI 辅助痕迹、逻辑断层，`(paper_id, model_id, prompt_version, input_hash)` 幂等）。
- **接口**：`GET /api/paper-library/events`（赛事分类与论文数/已评级数）、`POST /api/paper-library/events/{id}/papers`（上传 PDF/DOCX/DOC/MD/TXT 入库并解析正文）、`GET /api/paper-library/events/{id}/papers`（该赛事全部论文及每篇最新结果摘要）、`POST /api/paper-library/events/{id}/assess`（**同一赛事全部论文一起评级**，逐篇按 4 个一级 / 11 个二级指标标准评级并返回每篇结果）、`GET /api/paper-library/papers/{id}`（单篇完整 11 项指标证据详情）、`DELETE /api/paper-library/papers/{id}`（删除论文与留档）。
- **前端页面**：年份标签 + 5 类赛事卡片（论文数 / 已评级数）分类管理；选中赛事后拖拽上传论文（可批量拖入多篇）；点击「本赛事全部论文一起评级」；结果表逐篇展示解析状态、评级级别、综合总分、质量等级、4 个一级指标、模型/置信度，点「查看结果」在抽屉里展示 11 个二级指标得分、原文证据、AI 辅助痕迹与逻辑断层。上传论文只入库不评级，必须点批量评级才统一出结果；已评级且输入未变的论文再次批量评级自动复用，不重复调用模型。正文不可提取（扫描件/旧版 .doc）时该篇按 L1 规则兜底给分并注明非模型结论。
- **与「AI 预评级」页的关系**：管理端「AI 预评级」页不再使用赛事中心的推荐赛事（推荐赛事只负责报名、不参与评级），下拉框改为按年份分组列出论文库的 5 类评级赛事；选中后可上传论文到该赛事、点击「发起 AI 预评级（本赛事全部论文）」批量评级，并逐篇展示结果与详情抽屉，与「论文库与批量评级」页共用同一套数据与接口。
- **与业务赛事打通（学生/教师/专家/管理员四端统一 5 类赛事选项）**：每场论文库赛事自动对应一条 `competitions` 记录（`paper_library_events.competition_id`，Alembic 迁移 `b7e1d9c4a2f0`；2027–2031 共 25 场，标题如「2027年浙江树人学院校预赛6月」）。四端所有赛事下拉/赛事中心统一通过 `GET /api/competitions?event_only=true` 只列出这 25 场评级赛事；赛事为 `SUBMISSION_OPEN` 且开启提交前学校审核，学生仍可建队、报名（自动通过）、上传、送校审、正式提交，提交后自动触发 AI 预评级。
- **真实赛程时间**：比赛开始取赛事月份 1 日 08:00，持续 72 小时；**报名开放时间为比赛开始前 2 个月**（同月同日 00:00），**报名截止为比赛开始前一天 23:59:59**；评审截止为提交截止后 14 天，成绩发布于评审截止后 7 天，申诉窗口 7 天。示例：2027年数模国赛9月 → 报名 2027-07-01 至 2027-08-31，提交 2027-09-01 08:00 至 2027-09-04 08:00；2027年数模美赛1月 → 报名 2026-11-01 至 2026-12-31。赛程时间为展示口径；赛事进入 `SUBMISSION_OPEN` 阶段即视为可上传/送校审/正式提交，仅校验截止时间（`submission_closes_at`），未来月份开赛的赛事也可提前送审与提交演示。学生建队未填「所属学校」时默认继承建队账号的学校，确保同校教师在学校审核队列能匹配到该队伍并及时审核。
- **教师 / 评审专家查看并评审学生提交的论文**：
  - **先过教师端、专家端才可见（学校审核门槛）**：规则集中在 `services/rules.py::expert_visibility_block`——作品必须已正式提交（`SUBMITTED/LOCKED`），且对开启「提交前学校审核」的赛事，`school_review_status=APPROVED` 且 `school_reviewed_version_id == current_version_id` 才向专家开放。教师未审核通过前：专家匿名池不显示、`POST /api/review-tasks/claim` 返回 409、管理员 `POST /api/review-tasks` 分配 409，匿名材料读取/下载与提交评分也拒绝；管理员特批提交绕过校审时仍保持待审，教师补审通过后才出现；换新版本旧校审自动失效。
  - `GET /api/competitions/{id}/submitted-papers`：教师看到本赛事学生提交的论文（队伍、学校、版本、文件名、正文前 1500 字预览，可经 `.../download` 下载原文件）；传 `include_pending=true`（教师端页面默认带）时同时列出「待学校审核 / 校审通过待正式提交 / 已退回」的作品并显示所处流程（教师审核→专家可见）；管理员看到已正式提交论文。评审专家只看到**已正式提交且通过校审**的**匿名评审池**（仅匿名编号 `PAPER-xxxxxxxx`、版本、文件大小与可评状态，不含队伍、学校、原始文件名）。
  - 教师端「提交前学校审核」页新增「本赛事学生已提交论文」表（查看正文/下载），并保留校审通过/退回；专家端「双盲匿名评审工作台」新增赛事选择与匿名评审池，点击「领取并评审」经 `POST /api/review-tasks/claim` 生成评审任务后进入原有匿名材料下载与按细则打分流程（同校回避、已评不可重复领取）。
- **示例数据**：启动种子会为「2027年浙江树人学院校预赛6月」写入 3 篇已提交示例论文（含正文解析）与 1 篇待学校审核作品，教师端、专家端与管理员赛事详情页打开即有数据。
- **查看数据库里的提交论文**：运行 `查看提交论文.py`（或双击 `查看提交论文.bat`），可按赛事关键字过滤、列出队伍/文件/版本/本地文件路径并支持 `--export 目录` 导出原文件；也可直接查 SQLite：`submissions → submission_versions → blob_objects`，文件位于 `app/backend/data/uploads/`。

### 3. 唯一约束进表

六条强制约束已写进 SQLAlchemy 模型：

| 约束 | 位置 |
|---|---|
| `(competition_id, name)` | `teams` |
| `(competition_id, team_id)` | `enrollments` |
| `(submission_id, reviewer_id)` | `review_tasks` |
| `(submission_id, version_no)` | `submission_versions` |
| `(md5, size_bytes)` | `blob_objects` |
| `(version_id, model_id, prompt_version, input_hash)` | `ai_review_records`（AI 预评级幂等键） |
| `(competition_id, submission_id, rule_code)` | `review_escalations`（同一作品同一规则只触发一次） |

---

## 测试

```powershell
cd app\backend
.\.venv\Scripts\python.exe -m pytest -q
```

当前 **322 个测试函数**（33 个测试文件），覆盖规则、全链路集成、匿名性对抗、契约回归、存储、AI 预评级、论文库分类收集与同赛事批量评级、5 类评级赛事四端联动与教师/专家查看评阅、学校审核、申诉、通知、统计、导出、协作、账号/规则、文档解析/OCR、外部通知、分页搜索、Alembic 迁移、暂停/自动推进、公告可见性、成绩发布/申诉联动、令牌安全、队伍邀请/导师确认、导出恢复、后台任务队列、成绩汇总查询预算、结果评语权限、定时通知自动派发与角色权限矩阵：

| 文件 | 测什么 | 数量 |
|---|---|---|
| `tests/test_rules.py` | 纯函数层：状态机、加权计算、聚合策略、并列名次、细则契约（含 PC-06 分值范围校验） | 27 |
| `tests/test_flow.py` | 全链路集成：走真实 HTTP 请求，覆盖正向流程与 403/409/415/422 负向边界 | 41 |
| `tests/test_anonymity.py` | 匿名评审的**对抗性**边界：专家之间的越权、身份反推、评分不可变 | 10 |
| `tests/test_contract.py` | 回归基线：12 状态、权重合计 100、AI 不进加权、匿名 schema 无身份字段 | 24 |
| `tests/test_storage.py` | 存储层：流式写入、超限清理、md5 去重 | 10 |
| `tests/test_completion.py` | 账号与改密、规则档案、复核进汇总、归档快照、申诉附件/窗口、特批提交、队伍维护、专家进度、定时通知 | 13 |
| `tests/test_document_ocr.py` | DOCX/PDF 文本提取、扫描件入 OCR 队列、OCR 回填/失败/重试、旧版 .doc | 3 |
| `tests/test_notifications_external.py` | EMAIL/WEBHOOK 失败记录、定时外部通知派发、重试成功、非法通道 | 3 |
| `tests/test_pagination.py` | 赛事/通知/审计/提交/评审任务/报名列表的分页、搜索与状态筛选 | 3 |
| `tests/test_migrations.py` | Alembic baseline 在空库升级出全部表与新增列且幂等 | 1 |
| `tests/test_next_completion.py` | 暂停/恢复、自动推进、公告可见性、评审提醒/替换/复核通知、发布去重与撤下、申诉联动重算、MIME/版本回退/LOCKED | 7 |
| `tests/test_auth_security.py` | refresh 轮换与复用拒绝、登出吊销、登录限流、密码强度策略 | 4 |
| `tests/test_teams_export_stats.py` | 邀请码加入/容量、导师确认绑定、ZIP 归档包、归档恢复副本、统计时间范围/分布 | 4 |
| `tests/test_jobs_ocr.py` | 持久化队列成功/重试/任务 API、Windows 真实 OCR 后台识别回填、引擎禁用失败与重试恢复 | 3 |
| `tests/test_results_query_budget.py` | 成绩汇总 SELECT 预算（OP-01：10 队 ≤10 条，改前 38 条） | 1 |
| `tests/test_results_comments.py` | 已发布结果附带匿名专家评语；草稿/非本队不可见 | 1 |
| `tests/test_notification_auto_dispatch.py` | 到期站内/外部通知由后台循环自动派发 | 1 |
| `tests/test_role_permissions.py` | 角色权限矩阵：学生账号跨赛事建队当队长；队员版本管理/上传提交边界；教师复审；专家不可看结果 | 6 |
| `tests/test_ai_provider_ollama.py` | AI 接入本地模型：提示词契约、思考链/代码围栏剥离、维度归一、证据落地、风险合并、非法输出拒绝与引擎状态（MockTransport，不依赖真实模型） | 19 |
| `tests/test_ai_rubric.py` | AI 评级标准：4 个一级 / 11 个二级指标权重合计 100、等级阈值、启发式指标覆盖、AI 辅助痕迹与逻辑断层检测、L2 提示词覆盖全部指标 | 5 |
| `tests/test_paper_library.py` | 论文库：2027 起 25 场赛事种子与权限；上传入库/同赛事去重/跨赛事收录；同赛事全部论文批量评级与每篇结果；11 项详情证据、幂等复用、模型切换、删除与 404 | 4 |
| `tests/test_event_competitions.py` | 5 类评级赛事接入业务流程：四端赛事选项 25 场；学生建队报名提交→教师校审/查看正文/下载；专家匿名池/领取任务/匿名材料/打分/回避冲突/重复领取；校审通过前专家端不可见（含特批提交/分配/领取/材料/评分全链路拦截）；赛事示例数据幂等；未来赛程提前送审与建队默认学校 | 6 |
| 其余模块测试 | AI 预评级（每篇必出分、提交自动触发、模型失败规则兜底与重试升级、上传即时评级）、学校审核、申诉、通知、统计、导出、协作、评审运营、演示闭环 | 126 |

### 后台任务 worker 与 OCR 引擎

```powershell
cd app\backend
# 处理当前队列后退出
.\.venv\Scripts\python.exe scripts\worker.py --once
# 常驻轮询（生产建议作为独立进程/服务启动）
.\.venv\Scripts\python.exe scripts\worker.py
```

- 任务 API（管理员）：`GET /api/jobs`、`POST /api/jobs/run-once`、`POST /api/jobs/{id}/retry`。
- OCR 引擎选择：`OCR_ENGINE=auto|win_ocr|rapidocr|tesseract|http|disabled`；Windows 环境零依赖使用系统 OCR；其他环境可 `pip install -e ".[ocr]"` 使用 RapidOCR + PyMuPDF，或配置 `OCR_HTTP_URL` 接入远程 OCR 服务。
- 上传的扫描件/解析失败文件会自动创建 `OcrTask` 并入队 `OCR_EXTRACT`，worker 识别成功后回填 `SubmissionVersion.parsed_text/parse_status/parse_method=ocr`，AI 预评级直接复用。

### 数据库迁移（Alembic）

```powershell
cd app\backend
.\.venv\Scripts\python.exe scripts\migrate.py upgrade head
# 或：.\.venv\Scripts\alembic.exe upgrade head
```

- 基线迁移位于 `migrations/versions/*_baseline_schema.py`，覆盖当前全部表与新列。
- 已有开发库（由 `create_all` 建出、无 `alembic_version`）首次接入先确认结构与基线一致，再执行 `python scripts/migrate.py stamp head`。
- 环境变量 `AUTO_MIGRATE=true` 时，应用启动执行 `alembic upgrade head`；默认仍保留 `create_all` 以便单机零配置启动。

集成测试用独立临时 SQLite，不碰开发库。覆盖的边界包括：

- 状态机：非法跳转 409、强制归档需原因、终态不可编辑
- 报名：非报名期建队 409、同赛事重名 409、人数上限、重复报名 409
- 提交：扩展名白名单 415、空文件 400、无版本提交 409、重复提交 409、**截止后上传 409**
- 评审：同校回避 409、重复分配 409、评语不足 10 字 400、分数越界 422、非专家读材料 403
- 成绩：未汇总就发布 409、草稿成绩对参赛方不可见、跨队读提交 403
- 匿名性（对抗视角）：
  - 材料 payload 里没有队伍名、学校、角色、邮箱，也没有 `storage_key` / 路径 / `submission_id`
  - 专家 A 读不到、也打不了专家 B 的任务（403）
  - 专家拉不到赛事全量任务列表（403），`/review-tasks/mine` 只返回自己的
  - 同一任务二次打分被 409 拒绝（评分即最终意见）
  - 库里即便存在 `ADVISORY` 记录，汇总也不计入
- 上传：超限文件抛 413 且**磁盘上不留半成品**；恰好等于上限允许，多 1 字节拒绝；空文件 400

---

## 验证记录

以下是在真实进程上跑出来的结果（非单元测试）：

| 步骤 | 观察 |
|---|---|
| 状态迁移 | `DRAFT → … → SUBMISSION_OPEN` 逐条成功，非法跳转被 409 挡住 |
| 报名期拦截 | 在 `SUBMISSION_OPEN` 建队返回「当前不在报名开放期」 |
| 版本上传 | v1、v2 递增；同一文件二次上传复用了同一 `blob_id`（md5 秒传生效） |
| 匿名材料 | `problem_code` 为 `作品编号 548D9FE6D3EC`，payload 无队伍名 |
| 打分 | 三档 88/86/90 → 总分 `87.6`，`authority=HUMAN` |
| 汇总发布 | `computed=1`、`rank=1`、状态 `PUBLISHED` |
| 审计 | 记录到 `CREATE/LOGIN/PUBLISH/SCORE/SUBMIT/TRANSITION/UPDATE` 七类动作 |
| 冷启动 | 全新临时目录（库和上传目录都不存在）→ 自动建嵌套目录 → 建表 → 种子 3 用户/1 赛事 → 登录/查赛事/读细则全部 200 |

前端 `pnpm exec tsc --noEmit` 无错误；`vite build` 在 OP-02 优化前为单个主入口 1,587,847 B，优化后主入口 836,513 B + 43 个 JS chunk（含 17 个页面懒加载 chunk）+ 1 个 CSS。

### 已验证 / 未验证的边界

诚实地标注一下：`docker compose up` 这条路径**写完没跑**（本机没有 Docker daemon）。Dockerfile 和 compose 的逻辑按最小镜像原则写好，但首次使用请做好需要小修的准备。真正跑通过的是本地直起 + 冷启动脚本。

---

## 实验四五交付与优化记录

实验四、五过程交付物与报告见 [exp4/README.md](../../experiments/exp4/README.md)：

- **PC-06 修复（v2）**：`services/rules.py::aggregate_values` 增加 `0..100` 分值范围校验，越界抛 `ValueError`。
- **OP-01 优化（v3）**：`routers/results.py::calculate_results` 消除 N+1 查询，10 队汇总 SELECT 38 → 10，新增 `tests/test_results_query_budget.py`。
- **OP-02 优化（v3）**：`frontend/src/App.tsx` 17 个页面改为路由懒加载 + `Suspense`，主入口 1,587,847 B → 836,513 B，JS 产物 1 → 43 个 chunk。
- **已知问题**：`ruff check app` 存在 331 条基线 lint 项（B008 等），本次未修改非范围代码；`docker compose up` 仍未本机实跑；部署形态为 SQLite + 本地存储 + `background_jobs` worker（PC-10）。

---

## 下一步

后续可推进的方向：

1. 清理基线 ruff lint 项（B008 `Depends` 默认参数、UP012/UP037、F401 等）
2. 换 PostgreSQL + MinIO，跑一遍压测
3. 按需引入 AntD 组件或拆公共依赖，继续降低前端主入口体积
4. 接入 Redis/Celery 替换 `background_jobs` 表 worker（生产形态）
5. 在具备 Docker 环境的主机验证 `docker compose up`
