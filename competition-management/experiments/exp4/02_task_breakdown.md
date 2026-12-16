# 02 · 实现范围与任务拆解

> 范围口径：10 条实现范围 = 9 条功能需求 + 1 项核心创新；任务清单 8 个（T-01～T-08）。
> 负责人：田典（范围与验收口径）、朱宏博（任务拆分与集成边界）。

---

## 1. 实现范围（10 条）

| 序号 | 编号 | 名称 | 优先级 | 核心验收 | 主要落点 |
|---|---|---|---|---|---|
| 1 | FR-002 | 发布、暂停和归档赛事 | 高 | 合法迁移通过、非法迁移 409、强制归档缺原因 400、暂停期间禁止操作 | `services/rules.py::validate_transition`、`routers/competitions.py` |
| 2 | FR-009 | 上传论文及附件 | 高 | 合法文件上传并版本化；扩展名 415、空文件 400、超限 413、截止后 409 | `routers/submissions.py`、`services/storage.py`、`services/upload_policy.py` |
| 3 | FR-011 | 提交、撤回和重新提交 | 高 | 截止后禁止提交 409；重复提交 409；提交写审计；撤回/重提按规则 | `routers/submissions.py::submit/withdraw`、`services/rules.py` |
| 4 | FR-013 | 分配评审任务 | 高 | 同校回避 409、重复分配 409、停用专家不可分配、任务含状态/截止/责任人 | `routers/reviews.py::create_review_task` |
| 5 | FR-014 | 匿名展示评审材料 | 高 | 材料无队伍名/学校/邮箱/存储路径；跨专家/非专家访问 403 | `routers/reviews.py::read_material/download_material` |
| 6 | FR-015 | 提交评分与评语 | 高 | 越界 422、评语 <10 字 400、二次评分 409、`authority=HUMAN` | `routers/reviews.py::submit_score`、`services/rules.py::compute_total` |
| 7 | FR-019 | 汇总成绩和排名 | 高 | 加权汇总排除 ADVISORY；并列名次正确；汇总修订可追溯；PC-06 范围校验生效 | `routers/results.py::calculate_results`、`services/rules.py` |
| 8 | FR-020 | 发布结果和获奖名单 | 高 | 未汇总发布 409；草稿对参赛方不可见；发布后普通用户可见 | `routers/results.py::publish_results/list_results` |
| 9 | FR-024 | 操作日志与审计 | 高 | 关键写操作留痕（对象、前后值、操作者、时间、原因）；仅管理员可读审计 | `services/audit.py`、`routers/audit.py`、各写路由 |
| 10 | 创新-01 | AI 预评级与确定性分流 | 高（创新） | `authority=ADVISORY` 不进加权；幂等；专家端仅风险标记无分数；五条复审规则触发留档 | `services/ai.py`、`routers/ai_assessments.py` |

### 范围外（支持主流程已实现，但不列入本次验收）

`FR-001`、`FR-003`、`FR-004`、`FR-005`、`FR-006`、`FR-007`、`FR-008`、`FR-010`、`FR-012`、`FR-016`、`FR-017`、`FR-018`、`FR-021`、`FR-022`、`FR-023`、`FR-025`、`FR-026`、`FR-027`、`FR-028`。

这些需求在原型中有对应实现（如创建赛事、报名审核、通知、申诉、导出、统计、协作、版本复审），但本次实验聚焦“发布 → 上传提交 → 匿名评审 → 汇总发布 → 审计”闭环与 AI 风险路由，不将其纳入 10 条验收口径。

---

## 2. 任务清单（T-01～T-08）

| 任务 | 名称 | 对应范围 / 依据 | 实现文件 / 符号 | 验收标准 |
|---|---|---|---|---|
| T-01 | 公共能力：鉴权 / 角色权限 / 审计 | FR-024、`boundary.md` §6–7、`tech-stack-python.md` §9 | `app/backend/app/core/{security,deps}.py`、`services/audit.py`、`routers/audit.py` | 无 token 401；越权 403；关键写操作留痕；审计仅管理员可读（403） |
| T-02 | 赛事生命周期 | FR-002、`boundary.md` §5、契约 1 | `services/rules.py::validate_transition`、`routers/competitions.py::transition/pause_competition/resume_competition` | 合法迁移通过；非法迁移 409；强制归档缺原因 400；暂停期间禁止迁移/报名/上传/评审 |
| T-03 | 作品上传 / 版本 / 截止提交 | FR-009/011、UC-003、契约 2 | `routers/submissions.py::upload_version/submit/withdraw`、`services/storage.py`、`services/upload_policy.py` | 扩展名 415；空文件 400；超限 413；截止后 409；版本递增；重复提交 409 |
| T-04 | 评审任务分配与匿名材料 | FR-013/014、UC-004、`MaterialRef` | `routers/reviews.py::create_review_task/read_material/download_material` | 同校回避 409；重复分配 409；材料无身份字段；跨专家/非专家 403 |
| T-05 | 评分提交 | FR-015、契约 3 | `routers/reviews.py::submit_score`、`services/rules.py::compute_total` | 越界 422；评语 <10 字 400；二次评分 409；`authority=HUMAN` |
| T-06 | AI 预评级与确定性分流 | 创新-01、`tech-stack-python.md` §10 | `services/ai.py::assess_version/evaluate_escalations`、`routers/ai_assessments.py` | ADVISORY 不进加权；同输入幂等；专家端仅风险标记无分数；五条规则触发留档 |
| T-07 | 成绩汇总与结果发布 | FR-019/020、UC-005、契约 3 | `routers/results.py::calculate_results/publish_results`、`services/rules.py::aggregate_values/aggregate_scores/assign_ranks` | 未汇总发布 409；草稿对参赛方不可见；汇总修订可追溯；PC-06 范围校验生效 |
| T-08 | 前端主流程集成 | 全部范围内页面、`architecture_decision.md` §3 | `frontend/src/App.tsx`、`pages/*`、`api/client.ts` | 角色菜单可见性正确；主流程页面可操作；`tsc --noEmit` 与 `vite build` 通过；深层路由直访可用 |

---

## 3. 拆解原则

- 按“公共能力 → 生命周期 → 上传提交 → 任务匿名 → 评分 → AI 分流 → 汇总发布 → 前端集成”的顺序拆分，每个任务只拥有明确文件边界，避免多智能体并行时互相覆盖。
- 每个任务在 `03_prompts/P-01.md`～`P-08.md` 中给出六要素提示词（角色、依据、任务与范围、约束、输出形式、验收标准），验收标准均包含正常、边界、异常三类用例。
