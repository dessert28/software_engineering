# 08 · 测试与验证记录

> 验证策略：从需求与契约文档取期望，不照抄实现；运行真实 `pytest`、前端类型检查/构建与浏览器冒烟。
> 执行日期：2026-12-16；工作目录除注明外为 `competition-management/app/backend`。

---

## 1. 实际执行命令与结果

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端全量测试 | `.venv/Scripts/python.exe -m pytest -q` | **278 passed**, 2 warnings（29 个测试文件） |
| 规则单测 | `.venv/Scripts/python.exe -m pytest tests/test_rules.py -q` | **27 passed**（含新增 PC-06 两项） |
| 聚合边界 | `.venv/Scripts/python.exe -m pytest tests/test_rules.py::TestAggregation -q` | 9 passed（含越界 `ValueError` 与 0/100 边界） |
| 查询预算 | `.venv/Scripts/python.exe -m pytest tests/test_results_query_budget.py -q` | **1 passed**（10 队 `SELECT`=10 ≤10；改前 38） |
| 前端类型检查 | `pnpm exec tsc --noEmit`（`frontend/`） | 退出码 0，无错误 |
| 前端构建 | `pnpm build`（`frontend/`） | 退出码 0；43 个 JS chunk + 1 CSS；主入口 836,513 B（改前 1,587,847 B） |
| 浏览器冒烟 | Chrome headless + CDP 登录真实后端/前端 | 管理员与专家关键路由可访问，无白屏、无运行时异常；仅 AntD 弃用警告 |
| 后端静态检查 | `.venv/Scripts/python.exe -m ruff check app` | **未通过（退出码 1）**：存在 331 条既有 lint 项（B008 `Depends` 默认参数、UP012/UP037、F401 等），为基线提交前既有问题，本次未修改非范围代码，仅如实记录 |

---

## 2. 用例表（TC-01～TC-15）

| 用例 | 范围 | 类型 | 测试 / 证据 | 结果 |
|---|---|---|---|---|
| TC-01 | FR-002 完整状态链路 | 正常 | `tests/test_flow.py::TestCompetitionLifecycle::test_full_state_walk` | 通过 |
| TC-02 | FR-009/011 上传+提交/版本递增 | 正常 | `tests/test_flow.py::TestSubmission::test_upload_and_submit`、`test_version_numbers_increment` | 通过 |
| TC-03 | FR-013/014/015 分配+匿名材料+评分 | 正常 | `tests/test_flow.py::TestReviewAndResult::test_assign_task_and_score`、`tests/test_anonymity.py::TestAnonymityBoundary::test_material_has_no_identity_leak` | 通过 |
| TC-04 | FR-019/020 汇总+发布 | 正常 | `tests/test_flow.py::TestReviewAndResult::test_calculate_and_publish` | 通过 |
| TC-05 | FR-011 截止后提交 | 异常/边界 | `tests/test_flow.py::TestSubmission::test_submission_locked_after_deadline`（409） | 通过 |
| TC-06 | FR-013 同校回避 | 异常 | `tests/test_anonymity.py::TestSelfReviewConflict::test_same_school_conflict_blocked`（409） | 通过 |
| TC-07 | FR-015 越界评分 | 异常 | `tests/test_flow.py::TestReviewAndResult::test_out_of_range_score_rejected`（422） | 通过 |
| TC-08 | 创新-01 风险标记不含分数、AI 不进加权 | 边界 | `tests/test_ai_assessments.py::test_judge_risk_flags_never_expose_score`、`tests/test_contract.py::test_advisory_is_never_weighted` | 通过 |
| TC-09 | FR-009 非法扩展名 | 异常 | `tests/test_flow.py::TestSubmission::test_wrong_extension_rejected`（415） | 通过 |
| TC-10 | FR-009 空文件 | 异常 | `tests/test_flow.py::TestSubmission::test_empty_file_rejected`（400） | 通过 |
| TC-11 | FR-002 非法迁移 / 强制归档缺原因 | 异常 | `tests/test_flow.py::TestCompetitionLifecycle::test_illegal_jump_rejected`（409）、`test_force_archive_needs_reason`（400） | 通过 |
| TC-12 | FR-024 非管理员读审计 | 异常 | `tests/test_flow.py::TestVisibilityRules::test_audit_requires_admin`（403） | 通过 |
| TC-13 | PC-06 越界分值汇总 | 边界/异常 | `tests/test_rules.py::TestAggregation::test_out_of_range_values_rejected`、`test_boundary_values_allowed` | 通过 |
| TC-14 | OP-01 10 队汇总 SELECT ≤10 | 性能回归 | `tests/test_results_query_budget.py::test_calculate_results_select_count_is_bounded` | 通过（38 → 10） |
| TC-15 | OP-02 多 chunk + 各路由可访问 | 性能/冒烟 | `pnpm build` 输出 + `evidence/*.png`（登录、赛事列表/详情、AI 预评级、成绩、审计、专家任务、匿名评阅弹窗） | 通过 |
| TC-16 | FR-021 已发布结果评语查看与权限边界 | 正常/越权 | `tests/test_results_comments.py::test_result_comments_available_only_after_publish_and_to_owner` | 通过 |
| TC-17 | FR-005 到期定时通知自动派发 | 正常/边界 | `tests/test_notification_auto_dispatch.py::test_background_loop_dispatches_due_in_app_and_external` | 通过 |
| TC-18 | 角色权限矩阵（建队/提交/复审/结果） | 权限/边界 | `tests/test_role_permissions.py` 6 项（含学生账号跨赛事建队当队长）；浏览器验证 JUDGE `/results` 重定向、MEMBER `/audit` 重定向、TEACHER `/my-team` 无建队按钮 | 通过 |

---

## 3. 补充验证

- 创新-01 幂等与复审：`tests/test_ai_assessments.py::test_batch_assess_and_idempotent`、`test_escalation_score_gap_and_idempotent` 通过。
- 匿名性对抗：`tests/test_anonymity.py` 10 项通过（跨专家 403、材料无路径、二次评分 409、ADVISORY 不加权等）。
- 契约回归：`tests/test_contract.py` 24 项通过（12 态、权重合计 100、匿名 schema 无身份字段）。
- 浏览器证据：
  - `evidence/01_login.png`：登录页；
  - `evidence/02_admin_competitions.png`：管理员赛事列表（种子赛事）；
  - `evidence/03_admin_competition_detail.png`：评审演示赛详情；
  - `evidence/04_admin_ai_assessments.png`：AI 预评级与分流队列（选中演示赛后可见 6 份分级记录）；
  - `evidence/05_admin_results.png`：成绩与划线；
  - `evidence/06_admin_audit.png`：审计日志；
  - `evidence/07_judge_tasks.png`：专家双盲评审任务；
  - `evidence/08_judge_material.png`：专家匿名评阅弹窗（仅显示风险标记，不显示 AI 分数）。

---

## 4. 不通过项关联

- 仅 `ruff check app` 未通过（331 条既有 lint 项，非本次改动引入，基线 `v1` 即存在）；无 A/B 级功能/契约测试失败。
- 其余全部通过，无失败用例需关联缺陷编号。
