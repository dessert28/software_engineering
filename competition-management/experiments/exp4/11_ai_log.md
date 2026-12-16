# 11 · AI 使用日志

> 工具：WorkBuddy 桌面端（课程统一版本，未留存具体版本号）。
> 格式参考 `competition-management/ai-log/README.md`：时间 / 工具 / 提示词编号 / 产物路径 / 人工改动与审查结论。
> 如实声明：`P-01`～`P-08` 按既有原型实现与任务拆解整理归档；`P1-02`～`P1-04` 依据仓库既有工作日志（`.workbuddy/memory/`）整理；**本次实际新执行并验证的是 P1-01、OP-01、OP-02**。

---

## 1. 任务实现提示词（P-01～P-08）

| 时间 | 工具 | 提示词 | 产物路径 | 人工改动 / 审查结论 |
|---|---|---|---|---|
| 2026-11-18～12-02（按既有原型实现整理） | WorkBuddy 桌面端（版本未留存） | `P-01` | `app/backend/app/core/{security,deps}.py`、`services/audit.py`、`routers/audit.py`；`03_prompts/P-01.md` | 审查 JWT/角色依赖与审计字段；测试 `test_flow.py::TestAuth`、`test_audit_requires_admin` 通过 |
| 2026-11-18～12-02（按既有原型实现整理） | WorkBuddy 桌面端（版本未留存） | `P-02` | `app/backend/app/services/rules.py`、`routers/competitions.py`；`03_prompts/P-02.md` | 人工确认 12 态迁移表与强制归档 400/409 口径；`test_full_state_walk` 通过 |
| 2026-11-18～12-02（按既有原型实现整理） | WorkBuddy 桌面端（版本未留存） | `P-03` | `app/backend/app/routers/submissions.py`、`services/{storage,upload_policy}.py`；`03_prompts/P-03.md` | 审查扩展名/空文件/超限/截止边界；`TestSubmission` 通过 |
| 2026-11-18～12-02（按既有原型实现整理） | WorkBuddy 桌面端（版本未留存） | `P-04` | `app/backend/app/routers/reviews.py`；`03_prompts/P-04.md` | 复核匿名材料字段最小化与同校回避；`tests/test_anonymity.py` 10 项通过 |
| 2026-11-18～12-02（按既有原型实现整理） | WorkBuddy 桌面端（版本未留存） | `P-05` | `app/backend/app/routers/reviews.py::submit_score`、`services/rules.py::compute_total`；`03_prompts/P-05.md` | 人工核对权重计算与 `authority=HUMAN`；越界 422/评语 400/二次评分 409 通过 |
| 2026-11-21～12-02（按既有工作日志整理） | WorkBuddy 桌面端（版本未留存） | `P-06` | `app/backend/app/services/ai.py`、`routers/ai_assessments.py`、`tests/test_ai_assessments.py`；`03_prompts/P-06.md` | 人工确认 ADVISORY 不进加权、专家端仅风险标记；发现并修复 PC-11/PC-12（见下表） |
| 2026-11-18～12-02（按既有原型实现整理） | WorkBuddy 桌面端（版本未留存） | `P-07` | `app/backend/app/routers/results.py`、`services/rules.py`；`03_prompts/P-07.md` | 人工核对汇总修订/发布可见性；PC-06 与 OP-01 在本次修复/优化 |
| 2026-11-18～12-02（按既有原型实现整理） | WorkBuddy 桌面端（版本未留存） | `P-08` | `app/frontend/src/App.tsx`、`pages/*`、`api/client.ts`；`03_prompts/P-08.md` | 人工核对角色菜单与页面流程；OP-02 路由拆包后 `tsc`/`build`/浏览器冒烟通过 |

---

## 2. 缺陷修复提示词（P1-01～P1-04）

| 时间 | 工具 | 提示词 | 产物路径 | 人工改动 / 审查结论 |
|---|---|---|---|---|
| 2026-12-16（本次实际执行） | WorkBuddy 桌面端（版本未留存） | `P1-01`（PC-06） | `app/backend/app/services/rules.py::aggregate_values`、`tests/test_rules.py::TestAggregation`；`03_prompts/P1-01.md` | 人工确认空集先返回 0.0、ADVISORY 仍先排除；新增 [-1,80]/[101,80] 抛 `ValueError`、[0,100]/[100] 边界用例；`test_rules.py` 27 passed |
| 2026-12-02（依据 `.workbuddy/memory/2026-12-02.md` 整理） | WorkBuddy 桌面端（版本未留存） | `P1-02`（PC-11） | `app/backend/app/services/ai.py::evaluate_escalations`；`03_prompts/P1-02.md` | 人工复核预查已触发集合 + `begin_nested` savepoint；`test_escalation_score_gap_and_idempotent` 通过 |
| 2026-11-21（依据 `.workbuddy/memory/2026-11-21.md` 整理） | WorkBuddy 桌面端（版本未留存） | `P1-03`（PC-12） | `app/backend/app/services/ai.py`、`routers/ai_assessments.py`；`03_prompts/P1-03.md` | 人工确认为何 `Submission` 无 `competition_id`，改为 join `Enrollment`；`tests/test_ai_assessments.py` 13 项通过 |
| 2026-11-23（依据 `.workbuddy/memory/2026-11-22.md` 工作日志整理） | WorkBuddy 桌面端（版本未留存） | `P1-04`（PC-13） | `app/frontend/vite.config.ts`；`03_prompts/P1-04.md` | 人工复核 Windows Node 22 下 IPv6 绑定问题；显式 `host: '127.0.0.1'`，浏览器冒烟通过 |

---

## 3. 优化提示词（OP-01 / OP-02）

| 时间 | 工具 | 提示词 | 产物路径 | 人工改动 / 审查结论 |
|---|---|---|---|---|
| 2026-12-16（本次实际执行） | WorkBuddy 桌面端（版本未留存） | `OP-01` | `app/backend/app/routers/results.py::calculate_results`、`tests/test_results_query_budget.py`；`03_prompts/OP-01.md` | 人工确认批量 join 查询与结果字典映射，保持评分过滤/排名/快照/审计不变；实测 SELECT 38 → 10，预算测试通过 |
| 2026-12-16（本次实际执行） | WorkBuddy 桌面端（版本未留存） | `OP-02` | `app/frontend/src/App.tsx`；`03_prompts/OP-02.md` | 人工确认 17 个页面 lazy + Suspense、路由映射不变；`tsc --noEmit` 0 错误，构建主入口 1,587,847 → 836,513 B，浏览器逐路由冒烟通过 |

---

## 4. 人工审查总结

- 所有 AI 产出均经人工核对需求依据、接口契约与边界条件后再提交；未直接采纳未经验证的生成结果。
- AI 最常出现的偏差是遗漏边界/契约口径（PC-06 未校验分值范围、PC-11 事务回滚导致懒加载异常、PC-12 字段假设错误），均通过测试与人工检查发现并修复。
- 不虚构额外会话：本表只记录仓库可追溯的原型实现阶段与本次实际执行的 P1-01/OP-01/OP-02；实验一～三的 AI 使用记录见各自目录的 `ai_log.md`。
