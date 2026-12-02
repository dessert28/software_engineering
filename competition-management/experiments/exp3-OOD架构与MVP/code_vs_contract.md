# 代码 vs 契约一致性检查（Step 8）

> 人工检查，对应 Word 报告 6.2。检查口径：以 `method_contracts.md` 为准，逐条核对真实代码（`app/backend/`）与代码骨架（`src/`）；不一致处必须显式记录，不悄悄改写契约。

## 1. 逐方法检查表

| 方法 | 契约前置条件 | 代码是否校验 | 契约后置条件 | 代码是否满足 | 问题 |
|---|---|---|---|---|---|
| `validate_transition` | 合法状态；强制归档须有非空理由 | ☑ 是 | 非法抛错、状态不变 | ☑ 是 | 无；`reason.strip()` 防空白 |
| `submit` | 时间窗 / 状态 / 版本 / 授权 | ☑ 是 | 状态变更 + 审计 + 回执 | ☑ 是 | 409 场景已由 `tests/test_flow.py` 覆盖 |
| `aggregate` | authority 合法；分值范围 | □ 是 ☑ 否（依赖评分提交端校验） | 排除 ADVISORY；两位小数 | ☑ 是 | 缺少二次范围校验，见下方修正记录 |
| `assignTask`（补充） | 回避关系 / 重复分配检查 | ☑ 是 | 生成匿名 `materialRef` | ☑ 是 | 实验二类图缺 `MaterialRef`，已补入设计类图 |
| `assessVersion`（补充） | 版本存在、输入哈希幂等 | ☑ 是 | 结果 ADVISORY，不加权 | ☑ 是 | 专家端仅暴露 `risk_flags`，防锚定 |

## 2. 证据索引

| 检查项 | 真实代码位置 | 骨架位置 | 测试证据 |
|---|---|---|---|
| 状态迁移合法性 + 强制归档原因 | `app/backend/app/services/rules.py::validate_transition`、`app/core/constants.py::STATE_TRANSITIONS / FORCE_ARCHIVE_SOURCES` | `src/services.py::RulesService.validate_transition` | `app/backend/tests/test_rules.py` |
| 提交时间窗 / 状态 / 版本 | `app/backend/app/services/rules.py::{is_submission_open,ensure_submittable}`、`app/backend/app/routers/submissions.py::submit` | `src/services.py::SubmissionService.submit` | `app/backend/tests/test_flow.py` |
| 审计留痕 | `app/backend/app/services/audit.py`、`AuditAction.SUBMIT` | `src/services.py::ListAuditSink` | `app/backend/tests/test_contract.py` |
| 评分汇总排除 ADVISORY | `app/backend/app/services/rules.py::aggregate_scores / compute_total / assign_ranks` | `src/services.py::ScoreService.aggregate` | `app/backend/tests/test_contract.py`、`app/backend/tests/test_ai_assessments.py` |
| 匿名映射 | `app/backend/app/routers/reviews.py::create_review_task / read_material`（`material_ref=uuid4().hex[:12].upper()`） | `src/model.py::ReviewTask.material_ref` | `app/backend/tests/test_anonymity.py` |
| AI 只做风险路由 | `app/backend/app/services/ai.py::assess_version / evaluate_escalations`（`authority=ADVISORY`） | `src/model.py::ScoreAuthority` | `app/backend/tests/test_ai_assessments.py` |

`src/selftest.py` 对三个核心契约做离线可执行校验，已全部通过（21 项）；命令：`python -m src.selftest`（在 `exp3-OOD架构与MVP/` 下执行）。

## 3. 不一致与人工修正记录

### 3.1 `ScoreService.aggregate` 未二次校验分值范围

- **发现**：`aggregate_scores` 直接读取 `ScoreRecord.total_score` 参与平均，依赖 `submit_score` 端的前置校验；若数据库里出现越界脏数据（如手工改库、旧版本导入），汇总不会拦截。
- **人工修正计划**：在实验四代码骨架中补防御性断言 `0 <= total_score <= 100` 与对应单测；本实验保持设计/代码口径一致，不擅自改动实现。
- **契约侧处理**：`method_contracts.md` 契约 3 的前置条件继续保留 `HUMAN 记录 total_score ∈ [0,100]`，不因实现缺失而降低要求。

### 3.2 `MaterialRef` 在实验二缺失

- **发现**：实验二初始类图的 `ReviewTask` 只有 `materialRef` 属性，没有独立实体，无法表达「随机 UUID ↔ 真实 SubmissionVersion」映射的只读权限边界。
- **人工修正**：本次设计类图新增 `MaterialRef` 实体（仅管理员可读映射），代码以 `ReviewTask.material_ref` 字段实现，专家端 DTO 只返回匿名号与评分表。

### 3.3 AI 初稿与契约的两处偏差（已在骨架中人工修正）

- 强制归档缺原因原本统一抛 409 → 改为 400，与真实代码一致；
- Controller 漏传 `operator` / `operator_role` → 补齐转交，权限校验统一在 Service 层完成。

## 4. 结论

三个核心契约中，`validate_transition` 与 `submit` 前置/后置均与代码一致；`aggregate` 的后置条件（排除 ADVISORY、两位小数、策略退化）满足，前置的分值范围校验存在**已知缺口**并已给出实验四的修正计划。补充检查项 `assignTask`、`assessVersion` 与代码一致。本报告与 `architecture_decision.md`、`design_class_diagram.puml`、`sequence_diagrams.puml`、`method_contracts.md`、`src/` 使用同一套术语与编号。
