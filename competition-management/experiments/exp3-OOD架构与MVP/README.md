# 实验三 · OOD 系统架构 / MVP / 类图

> **状态：8 项交付物已补齐（2026-11-24）**
> Word 报告：`../../../sy3/实验三_OOD系统架构MVP设计与类图_学生填写模板_v1.docx`

---

## 实验信息

| 项 | 内容 |
|---|---|
| 课程 | 软件工程 |
| 实验 | 实验三：面向对象设计（OOD）系统架构 / MVP / 类图 |
| 组别 | 两人组 |
| 命题 | 数学建模比赛管理系统（沿用实验一、二，不得更换） |

---

## 已备好的输入

写这个实验需要的材料都已经在仓库里：

| 输入 | 位置 | 用途 |
|---|---|---|
| 17 个业务对象 + CRC 卡片 | [exp2/business_objects.md](../exp2-业务对象识别与用例图建模/business_objects.md) | 类图的直接来源 |
| 初始类图 | [exp2/initial_class_diagram.puml](../exp2-业务对象识别与用例图建模/initial_class_diagram.puml) | 在此基础上细化 |
| 5 个用例规约 | [exp2/usecase_specs.md](../exp2-业务对象识别与用例图建模/usecase_specs.md) | 时序图与职责分配的依据 |
| 28 条功能需求 | [docs/functional-requirements.md](../../docs/functional-requirements.md) | 确认架构覆盖全部 P0 |
| 12 态生命周期 | [docs/boundary.md](../../docs/boundary.md) | 状态机设计 |
| 纯 Python 架构 | [docs/tech-stack/tech-stack-python.md](../../docs/tech-stack/tech-stack-python.md) | 分层与模块划分 |

---

## 必须解决的五个遗留问题

这五个问题从实验一、二的 README 里累积下来，实验三必须给出结论：

| # | 问题 | 来源 | 建议方向 |
|---|---|---|---|
| 1 | `CollaborationNote` 的边界：队员之间，还是管理员与队伍之间？ | 实验二 | 拆成两个对象，或明确只保留一种语义 |
| 2 | `ReviewTask` 与 `ScoreRecord` 是否合并 | 实验二 | 若支持多次改分则保留分离；若只记最终分则合并 |
| 3 | **匿名评审的映射关系未建模** | 实验二 | 新增 `MaterialRef`，专家侧只见随机 UUID，与 `SubmissionVersion` 的映射表仅管理员可读 |
| 4 | 实验一的需求表只有 14 条，完整版 28 条 | 实验一 | 在架构的模块划分里确认每条 FR 都有落点（对照表） |
| 5 | 原型只有首页 | 实验一 | MVP 设计需补：个人中心四态、评审工作台、管理端看板 |

---

## 交付物清单（与 Word 报告「一、提交物构成」一致）

```
exp3-OOD架构与MVP/
├── README.md                    # 本索引
├── architecture_decision.md     # ① 架构分析 + 人工论证 + MVP 范围（含 28 条 FR 落点、12 态状态机）
├── design_class_diagram.puml    # ② 设计类图（Controller / Service / DAO 三层 + 18 个实体）
├── sequence_diagrams.puml       # ③ 3 个顺序图（UC-002 / UC-003 / UC-004）
├── method_contracts.md          # ④ 3 个方法契约（前置 / 后置 / 不变式）
├── src/                         # ⑤ 代码骨架（AI 生成 + 人工修正）+ 契约自检
├── code_vs_contract.md          # ⑥ 代码 vs 契约一致性检查表
├── group_roles.md               # ⑦ 小组分工表 + 原创性声明
└── ai_log.md                    # ⑧ AI 使用日志（Step 1 + Step 7，共 2 次）
```

Word 报告单独放在仓库根目录 `sy3/` 下，不在本目录内。架构图作为 PlantUML 代码块内嵌于 `architecture_decision.md`；赛事状态机表也在该文件中，故未另设文件。

自检方法：在本目录执行 `python -m src.selftest`（3 个核心契约，21 项检查）。

---

## 建议的推进顺序

```mermaid
flowchart LR
    A["① 定 MVP 范围<br/>从 28 条 FR 里挑 P0"] --> B["② 画状态机<br/>12 态与转换条件"]
    B --> C["③ 细化类图<br/>解决 5 个遗留问题"]
    C --> D["④ 画时序图<br/>报名·提交·评审三条主线"]
    D --> E["⑤ 写架构说明<br/>分层与模块落点"]
    E --> F["⑥ 补原型<br/>个人中心四态·评审台"]
```

先定 MVP 范围再画图，否则类图会画进 V2 的东西，返工成本高。

---

## 验收自检

- [x] 28 条 FR 每条都能在架构里找到落点 — `architecture_decision.md` §6 对照表
- [x] 12 态生命周期的每个转换都有触发条件与权限约束 — `architecture_decision.md` §7
- [x] 5 个遗留问题都有明确结论（不是「待定」）— `architecture_decision.md` §8
- [x] 类图里没有实现细节泄漏（无文件路径、无 HTTP 状态码）— `design_class_diagram.puml`
- [x] 时序图覆盖报名、提交（含截止锁定）、匿名评审三条主线 — `sequence_diagrams.puml`
- [ ] 原型覆盖个人中心四态 — 实验一原型仅首页，按 MVP 取舍列入 V1/V2，不在本实验交付
- [x] AI 参与范围声明与 `ai_log.md` 一致（共 2 次决策性使用）
- [x] 8 项交付物齐全且与 Word 报告一致
- [x] `python -m src.selftest` 通过（3 个核心契约 / 21 项检查）
