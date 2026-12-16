# 01 · 文档基线

> 核对日期：2026-12-16
> 基线提交：`ca3dc3e`（标签 `baseline`，实验三交付物与实验四五资料）
> 核对与裁定负责人：田典

---

## 1. 基线文档清单

| 文档 | 位置 | 版本 / 规模 | 状态 | 在本实验中的用途 |
|---|---|---|---|---|
| 功能需求 | `competition-management/docs/functional-requirements.md` | FR-001～FR-028，5 类角色 | ✅ 完整 | 实现范围与验收条件来源 |
| 系统边界 | `competition-management/docs/boundary.md` | 12 个生命周期状态、6 类参与角色（含系统运维人员）、§6–7 权限边界 | ✅ 完整 | 状态机、角色职责与数据权限依据 |
| 技术选型 | `competition-management/docs/tech-stack/tech-stack-python.md` | 纯 Python 栈；§10 AI 预评级六原则 | ✅ 完整 | 技术栈约束与创新-01 设计依据 |
| 用例规约 | `competition-management/experiments/exp2-业务对象识别与用例图建模/usecase_specs.md` | UC-001～UC-005 | ✅ 完整 | 任务 T-03/T-04/T-07 流程依据 |
| 架构决策 | `competition-management/experiments/exp3-OOD架构与MVP/architecture_decision.md` | 三层架构、模块化单体、MVP 范围、28 条 FR 落点 | ✅ 完整 | 分层、模块边界与 MVP 范围依据 |
| 方法契约 | `competition-management/experiments/exp3-OOD架构与MVP/method_contracts.md` | 契约 1～3（2026-11-22）+ 补充分项 | ✅ 完整 | `validate_transition` / `submit` / `aggregate` 前置后置依据 |
| 设计类图 | `competition-management/experiments/exp3-OOD架构与MVP/design_class_diagram.puml` | Controller / Service / DAO 三层 + 18 个实体（含 `MaterialRef`） | ✅ 完整 | 实体、关系与匿名映射依据 |
| 顺序图 | `competition-management/experiments/exp3-OOD架构与MVP/sequence_diagrams.puml` | UC-002 / UC-003 / UC-004 | ✅ 完整 | 报名、提交、匿名评审消息链依据 |
| 原型说明 | `competition-management/app/README.md` | v0.1 单机运行形态、启动步骤、默认账号 | ✅ 可用（测试数量口径过期，PC-14） | 原型启动、部署形态与默认账号依据 |
| 代码与契约检查 | `competition-management/experiments/exp3-OOD架构与MVP/code_vs_contract.md` | 契约 3 分值范围缺口已登记 | ✅ 完整 | PC-06 的来源与修正计划 |

补充：小组身份与分工取自 `experiments/exp3-OOD架构与MVP/group_roles.md`（田典 202405315424、朱宏博 202406315145、班级计算机科学与技术244班、指导教师丁健龙）。

---

## 2. 歧义与缺项裁定

| # | 歧义 / 缺项 | 事实 | 唯一裁定 | 负责人 |
|---|---|---|---|---|
| 1 | 实验一需求表只有 14 条，与完整 28 条不一致 | `exp1/functional_requirements.md` 为 FR-01～14；`docs/functional-requirements.md` 为 FR-001～028 | 以完整 28 条为准，沿用 `exp3/architecture_decision.md` §8 的裁定；实验一旧编号仅作历史记录 | 田典 |
| 2 | AI 预评级与确定性分流没有独立 FR 编号 | FR 表中无对应条目；`tech-stack-python.md` §10 明确“AI 是路由器不是评委”；`app/README.md` 已记录实现路径 | 记为 **创新-01**，关联 FR-015（评分）与 FR-018（复核），不新增或改写 FR 表 | 田典 |
| 3 | 原型部署形态与选型目标不同 | 选型目标 PostgreSQL 16 + Redis 7 + MinIO + Celery；`app/README.md` 实际为 SQLite（aiosqlite）+ 本地存储 + `background_jobs` 表 worker | 记为文档缺陷 **PC-10（C 级）**；按 `app/README.md`“同一套架构的可单机运行形态”执行，接口与数据行为以文档为准，生产目标不变 | 田典 |
| 4 | WorkBuddy 具体版本号 / 模型号未留存 | 仓库无版本记录；既有工作日志只写工具名 | 如实记录为“WorkBuddy 桌面端课程统一版本（未留存具体版本号）”，不猜测版本或模型名 | 田典 |

---

## 3. 基线核对结论

- 需求、边界、技术选型、用例规约、架构决策、契约、类图、顺序图与原型说明均可读取且相互引用一致。
- 实验一 14 条需求与完整 28 条的差异、创新-01 无 FR 编号、单机部署形态差异三项均在实现前完成裁定，未在编码阶段自行改需求。
- 基线标签 `baseline` 固定在 `ca3dc3e`，不移动历史提交；后续原型快照与修复分别提交为 `v1`、`v2`、`v3`、`final`。
