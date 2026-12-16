# 05 · 需求—设计—实现—测试追踪矩阵

> 范围 10 条（9 条 FR + 创新-01）；偏差编号 PC-01～PC-14 与 `06_defects.md` 保持一致。
> 测试路径均相对 `competition-management/app/backend/`。

---

## 1. 实现范围追踪（10 条）

| 编号 | 需求 | 设计依据 | 实现文件 / 符号 | 测试用例 | 结论 |
|---|---|---|---|---|---|
| FR-002 | 发布、暂停和归档赛事 | `boundary.md` §5 十二态；契约 1 `validate_transition`；`architecture_decision.md` 状态机 | `app/services/rules.py::validate_transition`、`allowed_next_states`、`ensure_not_paused`；`app/routers/competitions.py::transition`、`pause_competition`、`resume_competition` | `tests/test_flow.py::TestCompetitionLifecycle::test_full_state_walk`、`test_illegal_jump_rejected`、`test_force_archive_needs_reason`；`tests/test_rules.py::TestLifecycle` | 通过 |
| FR-009 | 上传论文及附件 | FR-009；UC-003；`boundary.md` §7 文件边界 | `app/routers/submissions.py::upload_version`；`app/services/storage.py`；`app/services/upload_policy.py` | `tests/test_flow.py::TestSubmission::test_upload_and_submit`、`test_version_numbers_increment`、`test_wrong_extension_rejected`、`test_empty_file_rejected`；`tests/test_storage.py` | 通过 |
| FR-011 | 提交、撤回和重新提交 | FR-011；UC-003；契约 2 `SubmissionService.submit` | `app/routers/submissions.py::submit`、`withdraw`；`app/services/rules.py::is_submission_open`、`ensure_submittable`、`ensure_version_before_deadline` | `tests/test_flow.py::TestSubmission::test_upload_and_submit`、`test_submission_locked_after_deadline`、`test_duplicate_submit_rejected` | 通过 |
| FR-013 | 分配评审任务 | FR-013；UC-004；类图 `ReviewTask` | `app/routers/reviews.py::create_review_task` | `tests/test_flow.py::TestReviewAndResult::test_assign_task_and_score`；`tests/test_anonymity.py::test_same_school_conflict_blocked`、`test_inactive_judge_cannot_be_assigned` | 通过 |
| FR-014 | 匿名展示评审材料 | FR-014；UC-004；`MaterialRef` 匿名映射；`boundary.md` §7 | `app/routers/reviews.py::read_material`、`download_material`（`material_ref`/`problem_code`） | `tests/test_anonymity.py::test_material_has_no_identity_leak`、`test_judge_cannot_read_other_judges_task`、`test_material_omits_file_storage_path`；`tests/test_contract.py::test_material_schema_has_no_identity_fields` | 通过 |
| FR-015 | 提交评分与评语 | FR-015；UC-004；契约 3 前置；`tech-stack-python.md` §10 | `app/routers/reviews.py::submit_score`；`app/services/rules.py::compute_total` | `tests/test_flow.py::TestReviewAndResult::test_assign_task_and_score`、`test_out_of_range_score_rejected`、`test_short_comment_rejected`；`tests/test_anonymity.py::test_second_score_from_same_judge_rejected` | 通过 |
| FR-019 | 汇总成绩和排名 | FR-019；UC-005；契约 3 `aggregate`；`code_vs_contract.md` PC-06 | `app/routers/results.py::calculate_results`；`app/services/rules.py::aggregate_values`、`aggregate_scores`、`assign_ranks` | `tests/test_flow.py::TestReviewAndResult::test_calculate_and_publish`；`tests/test_rules.py::TestAggregation::test_out_of_range_values_rejected`、`test_boundary_values_allowed`；`tests/test_results_query_budget.py::test_calculate_results_select_count_is_bounded` | 通过（PC-06 已修复；OP-01 已优化） |
| FR-020 | 发布结果和获奖名单 | FR-020；UC-005；`boundary.md` §7 | `app/routers/results.py::publish_results`、`list_results`、`withdraw_result` | `tests/test_flow.py::TestReviewAndResult::test_calculate_and_publish`、`TestVisibilityRules::test_draft_result_hidden_from_captain`；`tests/test_flow.py::TestReviewAndResult::test_publish_before_calculate_rejected` | 通过 |
| FR-024 | 操作日志与审计 | FR-024；`boundary.md` §6–7 | `app/core/security.py`；`app/core/deps.py`；`app/services/audit.py::record`；`app/routers/audit.py::list_logs` | `tests/test_flow.py::TestAuth::test_me_requires_token`、`TestVisibilityRules::test_audit_requires_admin`；`tests/test_contract.py` | 通过 |
| 创新-01 | AI 预评级与确定性分流 | `tech-stack-python.md` §10（AI 是路由器不是评委、两级评估、结构化解码、五条复审规则） | `app/services/ai.py::assess_version`、`evaluate_escalations`；`app/routers/ai_assessments.py` | `tests/test_ai_assessments.py::test_judge_risk_flags_never_expose_score`、`test_escalation_score_gap_and_idempotent`、`test_batch_assess_and_idempotent`；`tests/test_contract.py::test_advisory_is_never_weighted` | 通过（PC-11/PC-12 已修复） |

---

## 2. 偏差与缺陷清单（PC-01～PC-14）

| 编号 | 类别 | 关联需求 | 结论 | 等级 | 处理 / 证据 |
|---|---|---|---|---|---|
| PC-01 | 状态机合法性 | FR-002 | 一致 | 无 | 契约 1 与实现一致；`tests/test_flow.py::TestCompetitionLifecycle::test_full_state_walk`、`test_illegal_jump_rejected`、`test_force_archive_needs_reason` |
| PC-02 | 上传与提交窗口 | FR-009/011 | 一致 | 无 | 契约 2 与实现一致；`tests/test_flow.py::TestSubmission::test_upload_and_submit`、`test_submission_locked_after_deadline`、`test_wrong_extension_rejected`、`test_empty_file_rejected` |
| PC-03 | 匿名评审边界 | FR-013/014 | 一致 | 无 | `MaterialRef` 映射仅管理员可读；`tests/test_anonymity.py::test_material_has_no_identity_leak`、`test_same_school_conflict_blocked`；`tests/test_contract.py::test_material_schema_has_no_identity_fields` |
| PC-04 | 评分校验与权威性 | FR-015 | 一致 | 无 | 越界 422、评语 <10 字 400、二次评分 409、`authority=HUMAN`；`tests/test_flow.py::TestReviewAndResult::test_assign_task_and_score`、`test_out_of_range_score_rejected`、`tests/test_anonymity.py::test_second_score_from_same_judge_rejected` |
| PC-05 | 汇总与发布可见性 | FR-019/020 | 一致（范围校验另见 PC-06） | 无 | `tests/test_flow.py::TestReviewAndResult::test_calculate_and_publish`、`test_publish_before_calculate_rejected`、`TestVisibilityRules::test_draft_result_hidden_from_captain` |
| PC-06 | 汇总入口直接平均，未二次校验分值范围 | FR-019 / 契约 3 | 遗漏 → 已修复 | B | `app/services/rules.py::aggregate_values` 新增 `0..100` 校验；`tests/test_rules.py::TestAggregation::test_out_of_range_values_rejected`、`test_boundary_values_allowed`；提交 `v2` |
| PC-07 | 审计留痕与只读边界 | FR-024 | 一致 | 无 | 写操作统一调用 `services/audit.py::record`；`app/routers/audit.py::list_logs` 仅管理员；`tests/test_flow.py::TestVisibilityRules::test_audit_requires_admin` |
| PC-08 | AI 不进入加权、专家端防锚定 | 创新-01 | 一致（实现缺陷另见 PC-11/12） | 无 | `tests/test_contract.py::test_advisory_is_never_weighted`；`tests/test_ai_assessments.py::test_judge_risk_flags_never_expose_score` |
| PC-09 | 创新-01 需求表无独立 FR 编号 | 创新-01 | 文档缺陷，已在 `01_doc_baseline.md` 登记 | C | 记为“创新-01”，关联 FR-015/018；见 `01_doc_baseline.md` §2 |
| PC-10 | 单机部署形态差异（SQLite/本地存储/`background_jobs` vs PostgreSQL/Redis/MinIO/Celery） | 全部 | 文档缺陷，按“同一套架构的可单机运行形态”执行 | C | 见 `01_doc_baseline.md` §2、`04_prototype/README.md` §5 |
| PC-11 | AI 分流重复扫描事务回滚导致 `MissingGreenlet` | 创新-01 | 遗漏 → 已修复 | A | `app/services/ai.py::evaluate_escalations` 先查已触发集合 + `begin_nested` savepoint；`tests/test_ai_assessments.py::test_escalation_score_gap_and_idempotent`；来源 `.workbuddy/memory/2026-12-02.md`（本地工作日志，不随仓库提交） |
| PC-12 | AI 引擎使用不存在的 `Submission.competition_id` 抛 `AttributeError` | 创新-01 | 遗漏 → 已修复 | A | 改为 join `Enrollment` 取 `competition_id`；`tests/test_ai_assessments.py` 全通过；来源 `.workbuddy/memory/2026-11-21.md`（本地工作日志，不随仓库提交） |
| PC-13 | Windows Vite 仅绑定 IPv6，`127.0.0.1:5173` 打不开 | 前端主流程 | 遗漏 → 已修复 | C | `frontend/vite.config.ts` 显式 `host: '127.0.0.1'`；`pnpm dev` 后 127.0.0.1:5173 返回 200；来源 `.workbuddy/memory/2026-11-22.md`（本地工作日志，不随仓库提交） |
| PC-14 | 各 README 进度 / 测试数量口径过期 | 文档 | 文档缺陷，本次统一更新后关闭 | D | 根 `README.md`、`experiments/README.md`、`app/README.md` 已更新为最终实测口径 |

---

## 3. 追踪结论

- 10 条范围内需求均有明确设计依据、实现落点与可执行测试，结论全部“通过”。
- 无越界实现：本次未新增命题外功能，未改接口契约与表结构（除既有修复外）。
- A/B 级缺陷 PC-06、PC-11、PC-12 均已修复并回归；C/D 级文档/环境缺陷 PC-09、PC-10、PC-13、PC-14 已登记或修复关闭。
- 两项优化 OP-01/OP-02 不改变外部行为，详见 `09_ai_optimize.md`。
