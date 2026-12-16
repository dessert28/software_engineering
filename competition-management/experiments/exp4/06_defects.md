# 06 · 缺陷与偏差记录

> 本文件记录实际偏差 PC-06、PC-09～PC-14；一致项 PC-01～PC-05、PC-07、PC-08 见 `05_trace_matrix.md` 偏差清单。
> 分工：田典负责文档 / 需求 / 验收；朱宏博负责生成 / 集成 / 版本。

---

## 缺陷明细

| 编号 | 现象 | 期望 | 证据 | 等级 | 责任人 | 状态 |
|---|---|---|---|---|---|---|
| PC-06 | 成绩汇总入口 `aggregate_values` 直接平均，未二次校验分值范围，数据库脏数据可绕过评分提交端校验 | 契约 3 前置 `HUMAN 记录 total_score ∈ [0, 100]`，越界应拒绝 | `exp3/code_vs_contract.md` §3.1；`exp3/method_contracts.md` 契约 3；修复：`app/backend/app/services/rules.py::aggregate_values`；回归：`tests/test_rules.py::TestAggregation::test_out_of_range_values_rejected`、`test_boundary_values_allowed`、`test_no_scores_yields_zero`；提示词 `P1-01.md`；提交 `v2` | B | 田典（验收）/ 朱宏博（修复） | 已修复并回归 |
| PC-09 | 创新-01“AI 预评级与确定性分流”在 FR-001～028 中没有独立编号，需求追踪无法直接落号 | 有明确追踪标识且不擅改需求表 | `docs/functional-requirements.md` 无对应条目；`docs/tech-stack/tech-stack-python.md` §10；`app/README.md` 实现路径；裁定见 `01_doc_baseline.md` §2 | C | 田典 | 已登记，关联 FR-015/FR-018，跟踪为“创新-01” |
| PC-10 | 原型运行形态为 SQLite + 本地文件存储 + `background_jobs` 表 worker，与选型目标 PostgreSQL 16 + Redis 7 + MinIO + Celery 不同 | 文档明确可单机运行形态，接口/数据行为以文档为准，生产目标不变 | `app/README.md`“技术选型落地情况”；`04_prototype/README.md` §5；`docs/tech-stack/tech-stack-python.md` §4 | C | 田典（文档）/ 朱宏博（部署确认） | 已登记为文档缺陷，按单机形态验收，生产目标不变 |
| PC-11 | AI 分流 `evaluate_escalations` 重复扫描时唯一约束冲突触发 `session.rollback()`，使同事务对象过期，再访问 `submission.id` 触发异步懒加载 `MissingGreenlet` | 重复扫描幂等、无副作用，并发冲突以 savepoint 兜底 | `.workbuddy/memory/2026-12-02.md`（本地工作日志，不随仓库提交）；修复：`app/backend/app/services/ai.py::evaluate_escalations`（预查已触发集合 + `begin_nested`）；回归：`tests/test_ai_assessments.py::test_escalation_score_gap_and_idempotent`；提示词 `P1-02.md` | A | 朱宏博 | 已修复并回归 |
| PC-12 | AI 引擎与路由直接访问 `Submission.competition_id`，但 `Submission` 只有 `enrollment_id` 列，运行时报 `AttributeError` | 通过 `Enrollment` 关联解析所属赛事 | `.workbuddy/memory/2026-11-21.md`（本地工作日志，不随仓库提交）；模型 `app/backend/app/models/__init__.py::Submission`；修复：`app/backend/app/services/ai.py`、`app/backend/app/routers/ai_assessments.py::_competition_of_submission` join `Enrollment`；回归：`tests/test_ai_assessments.py`（12 项全通过）；提示词 `P1-03.md` | A | 朱宏博 | 已修复并回归 |
| PC-13 | Windows + Node 22 下 Vite 默认 `host=localhost` 只绑定 IPv6 `[::1]:5173`，`start.bat` 打开的 `http://127.0.0.1:5173` 打不开 | 开发服务器绑定 IPv4 `127.0.0.1:5173`，与代理目标一致 | `.workbuddy/memory/2026-11-22.md`（本地工作日志，不随仓库提交）；修复：`app/frontend/vite.config.ts` `server.host: '127.0.0.1'`；验证：`pnpm dev` 后 `127.0.0.1:5173` 返回 200；提示词 `P1-04.md` | C | 朱宏博 | 已修复并验证 |
| PC-14 | 根 README / `experiments/README.md` / `app/README.md` 中实验进度与测试数量口径过期（如 app README 写 259 个测试） | 进度、目录链接与最终测试数量一致 | 本次更新：根 `README.md` 进度表、`competition-management/experiments/README.md`、`competition-management/app/README.md`；最终实测见 `08_test.md` | D | 田典 | 本次统一更新后已关闭 |

---

## 等级口径

| 等级 | 定义 | 要求 |
|---|---|---|
| A | 阻塞主流程或导致运行时崩溃 | 必须修复并补回归测试 |
| B | 契约缺口或数据正确性风险 | 必须修复并补单测 |
| C | 文档不一致 / 环境配置问题，不阻塞主流程 | 登记并给出处理计划，可修复项修复 |
| D | 文案、过时计数等维护性问题 | 本次统一更新关闭 |

---

## 结论

- A 级 2 项（PC-11、PC-12）、B 级 1 项（PC-06）均已修复并回归，无遗留 A/B 级缺陷。
- C 级 PC-09、PC-10 为文档缺陷已登记并裁定；PC-13 已修复验证；D 级 PC-14 已关闭。
