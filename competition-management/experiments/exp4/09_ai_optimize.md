# 09 · AI 优化对比记录（OP-01 / OP-02）

> 两项优化均在真实代码上实施并实测，不改变接口、外部行为与依赖。

---

## OP-01 · 消除成绩汇总 N+1 查询

### 现状与证据

- 位置：`app/backend/app/routers/results.py::calculate_results`
- 原实现在遍历通过审核的报名时，循环内逐队执行三次查询：
  1. `select(Submission).where(Submission.enrollment_id == enr.id)`
  2. `session.get(Team, enr.team_id)`
  3. `select(CompetitionResult).where(competition_id == ..., team_id == ...)`
- 复杂度：队伍数 N 时约 **3N** 次额外查询。
- 改前实测：`tests/test_results_query_budget.py` 构造 1 场 `REVIEWING` 赛事、10 支队伍、10 条已通过报名、10 份提交、10 个已提交评审任务、10 条 `HUMAN` 评分，调用 `POST /api/competitions/{id}/results/calculate`，用 SQLAlchemy `before_cursor_execute` 统计全部 `SELECT`：
  **38 条 SELECT**（含 2 条鉴权查询、1 条赛事查询、1 条评审任务+1 条评分 selectinload、1 条复核、1 条报名、30 条逐队查询、1 条修订号查询）。

### 优化点

- 一次查询完成 `Enrollment` 左连接 `Submission`、内连接 `Team`，按 `enrollment_id` / `team_id` 建字典；
- 一次查询批量取出 `CompetitionResult.competition_id == competition_id` 且 `team_id.in_(scored_team_ids)` 的既有结果并建 `team_id → row` 字典；
- 循环内不再访问数据库；空集合时跳过 `IN` 查询；
- 保持评分过滤（排除 `ADVISORY`）、`aggregate_values`、`assign_ranks`、快照、修订号、审计与响应结构完全不变。

### 前后对比（10 队实测）

| 指标 | 改前 | 改后 |
|---|---|---|
| 单次汇总 `SELECT` 总数 | **38** | **10** |
| 随队伍数增长部分 | O(3N)（30 条） | 常数级（2 条批量查询） |
| `computed` | 10 | 10 |
| 响应状态 | 200 | 200 |

> 改后 10 条 = 2 条鉴权 + 1 条赛事 + 1 条评审任务 + 1 条评分 selectinload + 1 条复核 + 1 条报名 + 1 条提交/队伍联合查询 + 1 条结果批量查询 + 1 条修订号查询。

### 风险与处理

- 空报名/空结果：`if enrollment_ids` / `if scored_team_ids` 保护，不发起 `IN ()` 查询。
- 部分报名无提交：`LEFT OUTER JOIN Submission` 保留队伍信息，按原逻辑记入 `skipped`。
- 重复结果：`CompetitionResult` 有 `(competition_id, team_id)` 唯一约束，字典按 `team_id` 映射；既有冲突仍走 `IntegrityError` → 409。
- 查询顺序：仍按 `enrollment` 列表顺序计算 `scored`，`assign_ranks` 与结果排序不变。

### 回归

- 新增 `tests/test_results_query_budget.py::test_calculate_results_select_count_is_bounded`：断言 200、`computed == 10`、`SELECT` 数 ≤10。
- 相关：`tests/test_flow.py::TestReviewAndResult`、`TestVisibilityRules` 全部通过。
- 全量后端：**278 passed**；未引入新依赖。

---

## OP-02 · 前端按路由懒加载拆包

### 现状与证据

- 位置：`app/frontend/src/App.tsx`
- 原实现静态 import 17 个页面组件，`pnpm build` 产出单个主入口 chunk：
  `dist/assets/index-DKwkpP6i.js` = **1,587,847 bytes**（另有 1 个 CSS 文件），首屏需下载全部页面代码。

### 优化点

- 17 个页面组件改为 `lazy(() => import('./pages/XxxPage'))`；
- 保留 `AppLayout` 与 `RequireAuth` 急加载；
- 用 `<Suspense fallback={<div style={{ padding: 24 }}>加载中…</div>}>` 包住 `<Routes>`；
- 路由路径与组件映射不变，页面内部逻辑与依赖不变。

### 前后对比（实测）

| 指标 | 改前 | 改后 |
|---|---|---|
| 主入口文件 | `index-DKwkpP6i.js` | `index-B6LpD289.js` |
| 主入口大小 | **1,587,847 B** | **836,513 B**（-751,334 B，约 -47.3%） |
| JS 产物数量 | 1 | **43**（含 17 个页面 chunk 与共享 chunk） |
| CSS 产物 | 1 | 1（`index-CfDeO_jr.css`，6,854 B） |
| 构建结果 | 成功 | 成功（仍提示主入口 >500 kB，AntD 公共依赖集中） |

### 风险与处理

- 首屏 fallback：`Suspense` 显示“加载中…”，避免切换白屏。
- 直接访问深层路由：Vite dev/npm 构建下路由映射未变，已逐路由冒烟 `/competitions`、`/competitions/:id`、`/ai-assessments`、`/results`、`/audit`、`/judge`。
- 依赖集中：主入口仍包含 React/AntD 公共运行时代码，后续可按需引入或手动拆公共依赖；本次不改依赖。

### 回归

- `pnpm exec tsc --noEmit`：退出码 0，无类型错误。
- `pnpm build`：退出码 0，产出多 chunk。
- 浏览器（Chrome headless + CDP）真实登录冒烟：
  - 管理员 `admin@example.edu`：赛事列表、评审演示赛详情、AI 预评级（选中评审演示赛后可见 6 份分级记录）、成绩与划线、审计日志均可访问，无白屏；
  - 专家 `judge@example.edu`：双盲评审任务页与匿名评阅弹窗（仅风险标记，不显示 AI 分数）可访问；
  - 控制台仅有 Ant Design 5 的弃用警告（`Spin tip`、`Modal destroyOnClose`、`InputNumber addonAfter`），无运行时异常、无致命错误；
  - 截图证据：`evidence/01_login.png`～`evidence/08_judge_material.png`。

---

## 结论

- OP-01：10 队汇总 SELECT 由 38 降至 10，不再随队伍数线性增长；汇总结果、排名、修订与审计不变。
- OP-02：主入口由 1,587,847 B 降至 836,513 B，JS 产物拆为 43 个 chunk；路由与页面行为不变。
- 两项优化均未新增依赖、未改接口、未改外部行为；原有用例与新增回归用例全部通过。
