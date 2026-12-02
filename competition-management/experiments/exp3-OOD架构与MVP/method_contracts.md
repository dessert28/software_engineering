# 方法契约（Step 6）

> 三个核心契约均由二人组人工编写，与 Word 报告第五部分逐字对应。契约描述「方法承诺什么」，不描述实现细节；实现落点与检查结果见 `code_vs_contract.md`，代码骨架见 `src/`。

## 契约模板

```text
方法：XXXService.doSomething(param1, param2)
前置条件（pre）：pre1: ... ∧ pre2: ...
后置条件（post）：post1: ... ∧ post2: ...
不变式（inv）：inv1: ...
```

---

## 契约 1：赛事状态迁移校验

```text
方法：RulesService.validate_transition(current, target, reason)
前置条件（pre）：
  current ∈ CompetitionState
  ∧ target ∈ CompetitionState
  ∧ ( target ∈ allowed_next_states(current)
      ∨ ( target = ARCHIVED ∧ current ∈ FORCE_ARCHIVE_SOURCES ∧ reason.strip() ≠ '' ) )
后置条件（post）：
  合法迁移：无异常返回，且不修改任何状态；
  非法迁移：抛 HTTP 400/409，且赛事状态保持不变；
  强制归档：reason 写入审计，状态置为 ARCHIVED。
不变式（inv）：
  STATE_TRANSITIONS 映射不被调用修改；
  入参 reason 不被修改；
  操作者、时间、前后状态可追溯。
```

| 输入 | 期望输出 | 异常 |
|---|---|---|
| `DRAFT → REGISTRATION_OPEN` | 正常返回 | — |
| `DRAFT → ARCHIVED, reason="赛事取消"` | 正常返回，写审计 | — |
| `DRAFT → ARCHIVED, reason="   "` | 状态不变 | 400（缺少归档原因） |
| `REVIEWING → SUBMISSION_OPEN` | 状态不变 | 409（非法迁移） |
| `same → same` | 状态不变 | 400（已是目标状态） |

对应实现：`app/backend/app/services/rules.py::validate_transition`；`src/services.py::RulesService.validate_transition`。

---

## 契约 2：论文版本正式提交

```text
方法：SubmissionService.submit(submissionId, versionId, operator)
前置条件（pre）：
  operator 为授权队长（或 ADMIN）
  ∧ competition.state = SUBMISSION_OPEN
  ∧ now ∈ [submission_opens_at, submission_closes_at]
  ∧ current_version_id 存在
  ∧ submission.status ∉ { SUBMITTED, LOCKED }
后置条件（post）：
  status = SUBMITTED ∧ submitted_at = now
  ∧ 写 AuditAction.SUBMIT(version_id)
  ∧ 返回 SubmissionDTO；
  前置不满足：抛 HTTP 409，且状态、版本、审计均不变。
不变式（inv）：
  版本内容与 sha256 不变；
  其他队伍数据不可见；
  同一版本重复提交不产生第二条审计。
```

| 输入 | 期望输出 | 异常 |
|---|---|---|
| 窗口开放 + 有版本 + DRAFT | SUBMITTED + 回执 + 1 条审计 | — |
| 已过截止时间 | 状态不变 | 409 |
| 未上传版本 | 状态不变 | 409 |
| 已 SUBMITTED 再次提交 | 状态不变、审计不增加 | 409 |
| 非本队成员操作 | 数据不可见 | 403 |

对应实现：`app/backend/app/routers/submissions.py::submit` + `app/backend/app/services/rules.py::{is_submission_open,ensure_submittable}`；`src/services.py::SubmissionService.submit`。

---

## 契约 3：成绩汇总

```text
方法：ScoreService.aggregate(scores, strategy)
前置条件（pre）：
  每条 ScoreRecord.authority ∈ { HUMAN, ADVISORY }
  ∧ HUMAN 记录 total_score ∈ [0, 100]
  ∧ strategy ∈ { MEAN, TRIMMED_MEAN, MEDIAN }
后置条件（post）：
  返回 [0,100] 内保留两位小数的最终结果；
  ADVISORY 记录不参与加权；
  空集或全 ADVISORY 返回 0.0；
  专家数 < 3 时 TRIMMED_MEAN 退化为 MEAN。
不变式（inv）：
  入参列表不被修改、不写库；
  同输入同策略结果一致；
  并列判定容差 0.005 的口径不变。
```

| 输入 | 期望输出 |
|---|---|
| `[80, 90]` + MEAN | `85.0` |
| `[70, 80, 90]` + TRIMMED_MEAN | `80.0` |
| `[88, 90]` + TRIMMED_MEAN（专家 <3） | `89.0`（退化为 MEAN） |
| `[72, 90, 91]` + MEDIAN | `90.0` |
| 全 ADVISORY | `0.0` |
| 空集 | `0.0` |

对应实现：`app/backend/app/services/rules.py::aggregate_scores`、`compute_total`、`assign_ranks`；`src/services.py::ScoreService.aggregate`。

> 已知差异：当前实现的 `aggregate_scores` 依赖评分提交端保证 `total_score ∈ [0,100]`，未在本方法内二次校验。人工修正计划已登记在 `code_vs_contract.md`，安排在实验四补防御性断言与单测；本实验不擅自改动已一致的实现口径。

---

## 附录：一致性检查涉及的补充方法

以下两条不是「三个核心契约」的组成部分，仅在 `code_vs_contract.md` 中作为补充检查项出现，列此便于对照：

- `ReviewService.assign(expertId, submissionId, rubricId)`：前置为提交已截止、专家可用、无回避冲突、未重复分配；后置为生成 `materialRef` 与 `ReviewTaskDTO`；不变式为专家端永远看不到真实队伍身份。
- `AIService.assessVersion(versionId)`：前置为版本与文件对象存在、输入哈希可计算；后置为产出 `authority=ADVISORY` 的记录或 FAILED/SKIPPED 降级；不变式为同输入同提示词同阈值幂等、AI 分不进入成绩加权。
