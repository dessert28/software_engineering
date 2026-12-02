# 架构分析与 MVP 范围决策（Step 1—3）

> 命题：数学建模比赛管理系统（沿用实验一、二，命题与需求不得更换）
> 本文件对应 Word 报告第一部分「系统架构设计」与第二部分「MVP 范围划定」，是二人组人工拍板的结论；AI 输出只作为参考，详见 `ai_log.md`。

## 1. 输入与约束

| 输入 | 位置 | 用途 |
|---|---|---|
| 功能性需求 FR-001～FR-028 | `docs/functional-requirements.md` | 架构模块落点与 MVP 取舍依据 |
| 边界分析、12 态生命周期 | `docs/boundary.md` | 状态机与权限边界 |
| 业务对象 17 项、CRC 卡片 | `../exp2-业务对象识别与用例图建模/business_objects.md` | 实体层设计来源 |
| 用例图与 5 份用例规约 | `../exp2-业务对象识别与用例图建模/usecase_diagram.puml`、`usecase_specs.md` | 时序图与职责分配依据 |
| 初始类图 | `../exp2-业务对象识别与用例图建模/initial_class_diagram.puml` | 设计类图细化基线 |
| 技术栈选型 | `docs/tech-stack/tech-stack-python.md` | 分层与部署方案 |

约束：两人组、单机 Docker 演示；注册队伍规模约 100～500 支；并发集中在报名截止与成绩发布；论文与附件单赛季 GB 级；关键操作必须可审计；评审必须匿名。

## 2. AI 辅助架构分析（Step 1，仅供参考）

Prompt 原文见 `ai_log.md` §2。AI 给出的评分与推荐如下，采纳与否由二人组人工决定：

| 架构模式 | AI 适用性评分 | AI 推荐 | 本组是否采纳 |
|---|---|---|---|
| MVC | 7 / 10 | 备选（表现层可用） | ☑ 采纳（仅作为表现层组织方式） |
| 三层架构 | 9 / 10 | 推荐 | ☑ 采纳 |
| 微服务 | 4 / 10 | 不推荐 | □ 采纳 ☑ 不采纳 |

**未采纳微服务的理由**：首版是校内/校际赛事，模块化单体已覆盖 28 条 FR；两人组难以承担多服务部署、服务治理与分布式一致性成本。压力上来后再按队列与模块边界独立部署（L3 扩展位）。AI 的评分只用于提示风险，不替代决策。

## 3. 架构决策（Step 2，人工拍板）

| 决策项 | 选择 | 理由 |
|---|---|---|
| 架构模式 | 三层架构（表现层 MVC + 服务层 + 数据访问层） | 首版面向校内/校际赛事，两人组、单机演示；模块化单体分层即可覆盖 28 条 FR，边界清晰且易测试。微服务拆分的部署与一致性成本过高，留作 L3 扩展。 |
| 前端技术 | React 18 + Vite + TypeScript + Ant Design 5 | 报名表、评审看板等表格/表单密集，AntD 成熟；类型可由后端 OpenAPI 生成，减少联调；静态资源可 CDN 缓存。 |
| 后端技术 | FastAPI + SQLAlchemy 2.0 async + Celery + Redis | 纯 Python 栈与团队熟悉度匹配；async 适合 I/O 密集接口；规则/预评级/导出分队列；AI provider 可插拔，便于离线演示。 |
| 数据库 | PostgreSQL 16 + Redis 7 + MinIO | PG 保障报名与评分事务、规则版本可追溯；Redis 做缓存/分布式锁/队列；MinIO 存论文附件并预签名直传，API 保持无状态。 |

## 4. 系统架构图与依赖方向

架构图源（PlantUML）与Word报告图 3-1 对应：

```plantuml
@startuml
title 数学建模比赛管理系统——三层架构（模块化单体）
skinparam shadowing false
skinparam linetype ortho

package "表现层（MVC）" {
  [React SPA\n团队工作台 / 组织平台 / 专家评审台] as SPA
  [Nginx 静态接入] as NGINX
}

package "应用层（FastAPI）" {
  [Controller\n鉴权 · 参数校验 · DTO] as CTRL
  [Service\n状态机 · 规则 · 汇总 · AI 分流] as SVC
}

package "数据访问层" {
  [DAO / SQLAlchemy async] as DAO
  [(PostgreSQL 16)] as PG
  [(Redis 7\n缓存/锁/队列)] as REDIS
  [(MinIO\n论文附件)] as MINIO
}

package "异步层" {
  [Celery Worker\ndefault / ai_assess / export] as WORKER
  [Celery Beat] as BEAT
}

SPA --> NGINX : HTTPS
NGINX --> CTRL : REST / OpenAPI
CTRL --> SVC : 单向调用
SVC --> DAO : 单向调用
DAO --> PG
SVC --> REDIS
SVC --> MINIO : 预签名直传
BEAT --> WORKER
WORKER --> SVC
[AI Provider\nADVISORY 仅供参考] as AIPROVIDER
SVC ..> AIPROVIDER : 接口注入
note right of AIPROVIDER
  风险路由不进成绩加权；
  阈值版本化存 rule_profile
end note
@enduml
```

- **表现层**：React SPA（团队工作台 / 赛事组织平台 / 专家评审台），经 Nginx 接入。
- **应用层**：FastAPI Controller 无状态处理鉴权、参数校验与 DTO 转换；Service 承载业务规则（状态机、提交窗口、匿名映射、成绩汇总）。
- **数据访问层**：SQLAlchemy async DAO → PostgreSQL；Redis 承担缓存、分布式锁与队列；MinIO 存论文附件并预签名直传，API 保持无状态。
- **异步层**：Celery Worker（default / ai_assess / export）+ Beat 定时任务，按队列独立扩缩。
- **依赖方向**：Controller → Service → DAO → DB 单向；外部服务通过接口注入，不反向依赖。
- **AI 边界**：AI 只做风险路由（`authority=ADVISORY`），不进入成绩加权；阈值版本化存于 `rule_profile`。

## 5. MVP 范围划定（Step 3，核心评分项）

| 维度 | MVP 包含（先做） | MVP 不包含（后续迭代） | 不包含的理由 |
|---|---|---|---|
| 核心创新功能 | 赛事生命周期状态机、匿名评审 `MaterialRef` 映射、AI 预评级风险分流（ADVISORY）、确定性复审触发 | 获奖等级预测、跨赛事统计、分赛区管理、在线支付 | 需真实历史标签、多租户或支付资质，超出首版闭环与课程演示范围 |
| 基础支撑功能 | FR-001～004 赛事规则题目；FR-006～011 报名审核与提交锁定；FR-012～017 评审分配与评分；FR-019～021 成绩发布；FR-024 审计 | 通知中心、申诉复核、导出归档、团队协作、赛事统计、版本复审（P1/P2） | 优先级低且不影响主链路闭环，放入 V1/V2；审计与匿名必须首版具备 |
| 非功能需求 | 角色+赛事范围鉴权、文件类型/大小校验、评分越界校验、审计留痕、失败可恢复 | 全国级并发指标、CDN 边缘缓存、多租户计费、移动端推送 | 首版面向校内/校际规模，单机可演示；扩展位保留但不在 MVP 验收 |

**MVP 一句话定义**：让校内数学建模赛事的队长与管理员，在赛事周期内通过同一平台完成「报名 → 提交 → 匿名评审 → 成绩发布」的完整闭环，且关键操作可追溯。

**可演示路径（Demo Path）**：

1. 管理员创建赛事并配置时间节点 → 系统进入报名开放并展示规则与题目；
2. 队长注册队伍、上传论文并提交 → 系统校验格式与截止时间，锁定版本并生成提交回执；
3. 管理员分配匿名评审任务、专家提交评分 → 系统汇总成绩、发布结果，审计日志可查。

**Must 级需求覆盖校验**（实验一标记 Must 的四项均在 MVP 内）：

| Must 级 FR | 覆盖情况 | 说明 |
|---|---|---|
| FR-01（FR-001） | ☑ 在 MVP 内 | 创建赛事，P0，MVP 必须 |
| FR-02（FR-002/003） | ☑ 在 MVP 内 | 发布与规则版本，P0 |
| FR-03（FR-004） | ☑ 在 MVP 内 | 题目与公告，P0 |
| FR-04（FR-006～008） | ☑ 在 MVP 内 | 报名与资格审核，P0 |

## 6. 28 条功能需求在架构中的落点（每条都有归属）

| FR | 需求 | 优先级 | 承载模块 | MVP |
|---|---|---|---|---|
| FR-001 | 创建赛事 | P0 | CompetitionController / CompetitionService / Competition DAO | ✓ |
| FR-002 | 发布、暂停和归档赛事 | P0 | CompetitionService（状态机 `RulesService.validate_transition`）+ AuditLog | ✓ |
| FR-003 | 配置规则与时间节点 | P0 | RuleProfile / CompetitionService | ✓ |
| FR-004 | 发布题目、附件和公告 | P0 | ProblemSet / Announcement / CompetitionService | ✓ |
| FR-005 | 管理赛事通知 | P1 | NotificationService（接口预留，V1） | — |
| FR-006 | 注册队伍 | P0 | TeamController / EnrollmentService | ✓ |
| FR-007 | 管理成员与指导教师 | P0 | TeamController / Team / TeamMember | ✓ |
| FR-008 | 审核报名资格 | P0 | EnrollmentService / Admin 视角 | ✓ |
| FR-009 | 上传论文及附件 | P0 | SubmissionController / StorageService / BlobObject | ✓ |
| FR-010 | 管理论文版本 | P0 | SubmissionVersion / Submission DAO | ✓ |
| FR-011 | 提交、撤回和重新提交 | P0 | `SubmissionService.submit` + RulesService 时间窗 | ✓ |
| FR-012 | 管理评审专家 | P0 | ReviewController / User(JUDGE) | ✓ |
| FR-013 | 分配评审任务 | P0 | ReviewService.assign + MaterialRef | ✓ |
| FR-014 | 匿名展示评审材料 | P0 | MaterialRef / Judge 视角 DTO | ✓ |
| FR-015 | 提交评分与评语 | P0 | ScoreService / ScoreRecord | ✓ |
| FR-016 | 监控评审进度 | P0 | ReviewService（进度看板） | ✓ |
| FR-017 | 处理评审异常 | P0 | ReviewService（OVERDUE / REPLACED）+ AuditLog | ✓ |
| FR-018 | 评审复核 | P1 | RecheckService（V1） | — |
| FR-019 | 汇总成绩和排名 | P0 | `ScoreService.aggregate` / ResultController | ✓ |
| FR-020 | 发布结果和获奖名单 | P0 | ResultController / CompetitionResult | ✓ |
| FR-021 | 查看结果与评语 | P0 | ResultController（赛事+角色鉴权） | ✓ |
| FR-022 | 提交申诉 | P1 | Appeal / AppealService（V1） | — |
| FR-023 | 处理申诉与复核 | P1 | AppealService（V1） | — |
| FR-024 | 操作日志与审计 | P0 | AuditLog / AuditService（横切） | ✓ |
| FR-025 | 数据导出与赛事归档 | P1 | ArchiveRecord / ExportService（V1） | — |
| FR-026 | 赛事统计 | P2 | StatisticsService（V2） | — |
| FR-027 | 团队协作空间 | P1 | CollaborationNote / CollaborationService（V1） | — |
| FR-028 | 版本复审跟踪 | P2 | RecheckService（V2） | — |

## 7. 赛事生命周期状态机（12 态）

```
DRAFT → REGISTRATION_OPEN → REGISTRATION_CLOSED → QUALIFICATION_REVIEW
→ RUNNING → SUBMISSION_OPEN → SUBMISSION_CLOSED → REVIEWING
→ RESULT_PENDING → RESULT_PUBLISHED → APPEAL → ARCHIVED
```

| 当前状态 | 目标状态 | 触发条件 | 权限约束 / 留痕 |
|---|---|---|---|
| DRAFT | REGISTRATION_OPEN | 规则版本、题目、公告已发布且时间顺序合法 | 仅 ADMIN，写 TRANSITION 审计 |
| REGISTRATION_OPEN | REGISTRATION_CLOSED | 到达报名截止或管理员关闭 | 仅 ADMIN |
| REGISTRATION_CLOSED | QUALIFICATION_REVIEW | 报名截止且存在待审申请 | 仅 ADMIN |
| QUALIFICATION_REVIEW | RUNNING | 全部报名申请已审核完毕 | 仅 ADMIN，审核意见对队伍可见 |
| RUNNING | SUBMISSION_OPEN | 到达提交开放时间 | 仅 ADMIN，时间窗由 RuleProfile 控制 |
| SUBMISSION_OPEN | SUBMISSION_CLOSED | 到达提交截止，版本自动锁定 | 仅 ADMIN；截止后禁止撤回/重提 |
| SUBMISSION_CLOSED | REVIEWING | 已生成评审任务与评分表 | 仅 ADMIN，匿名映射此时生效 |
| REVIEWING | RESULT_PENDING | 全部（或按规则足够数量）评分完成 | 仅 ADMIN |
| RESULT_PENDING | RESULT_PUBLISHED | 汇总完成且发布前二次确认 | 仅 ADMIN，写 PUBLISH 审计 |
| RESULT_PUBLISHED | APPEAL | 有队伍在申诉期内提交申诉单 | ADMIN 受理，队长/教师提交 |
| APPEAL | ARCHIVED | 申诉处理结束，归档确认 | 仅 ADMIN，归档只读 |
| DRAFT / REGISTRATION_OPEN / REGISTRATION_CLOSED | ARCHIVED | 强制归档（赛事取消等） | 仅 ADMIN，`reason.strip() != ''`，写审计 |

状态常量与迁移表实现在 `app/backend/app/core/constants.py`；迁移校验契约见 `method_contracts.md` 契约 1。

## 8. 实验一、二遗留问题的结论

| # | 遗留问题 | 本实验结论 |
|---|---|---|
| 1 | `CollaborationNote` 的边界 | 只保留**队内协作**语义，归属 `Team`；不影响正式提交版本，管理员/专家不参与 |
| 2 | `ReviewTask` 与 `ScoreRecord` 是否合并 | **保持分离**：支持多次改分与复核，任务记录分配/逾期，评分记录分数/评语/权威级别 |
| 3 | 匿名评审映射未建模 | 新增 `MaterialRef`：随机 UUID ↔ `SubmissionVersion` 映射，专家侧只见 materialRef，映射表仅管理员可读 |
| 4 | 实验一 14 条 vs 完整 28 条 FR | 以 28 条为准，逐条落点见本文第 6 节对照表；14 条为实验一简化视图 |
| 5 | 原型只有首页 | MVP 演示路径补齐个人中心四态、评审工作台、管理端看板（以实验四实现为准） |

## 9. 与 Word 报告的一致性

本文的架构模式、技术选型、MVP 范围、演示路径、Must 覆盖、状态机、遗留问题结论与 `../../../sy3/实验三_OOD系统架构MVP设计与类图_学生填写模板_v1.docx` 第一、二部分一致；设计类图、顺序图、方法契约分别见同目录 `design_class_diagram.puml`、`sequence_diagrams.puml`、`method_contracts.md`。
