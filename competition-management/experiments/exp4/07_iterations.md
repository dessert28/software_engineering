# 07 · 迭代记录

> 标签固定在本地仓库，不推送远端；提交号由 `git rev-parse --short <tag>` 回填（`final` 由最终交付提交标签指向）。

| 轮次 | 标签 | 提交号 | 变更内容 | 回归结论 | 遗留问题 |
|---|---|---|---|---|---|
| baseline | `baseline` | `ca3dc3e` | 实验三 8 项交付物、Word 报告与实验四五资料（课程指导书、报告模板） | 文档基线核对通过（见 `01_doc_baseline.md`） | 实验四五过程交付物缺失；仅作为基线不移动历史提交 |
| v1 | `v1` | `d02ba23` | 提交实验四五原型快照：`app/` 全量源码/测试/迁移/脚本、`.github/workflows/ci.yml`、`.gitignore` 增补临时文件忽略 | 后端 pytest 可收集 267 项；前端可构建；`start.bat` 可启动 | 实验三遗留契约缺口 PC-06；性能与文档口径待处理 |
| v2 | `v2` | `a279637` | P1-01 修复 PC-06：`aggregate_values` 增加 `0..100` 范围校验；`tests/test_rules.py::TestAggregation` 新增越界与边界用例 | `tests/test_rules.py` 27 passed（含新增 2 项）；全量回归见 v3/final | 无 A/B 级；PC-06 关闭 |
| v3 | `v3` | `d5e994f` | OP-01 消除成绩汇总 N+1（批量 join + 字典映射）并新增 `tests/test_results_query_budget.py`；OP-02 前端 17 页面 `lazy` + `Suspense` 路由拆包 | 10 队汇总 SELECT 38 → 10；`tsc --noEmit` 0 错误；`pnpm build` 成功（43 个 JS chunk + 1 CSS，主入口 1,587,847 → 836,513 B）；查询预算测试通过 | 无 A/B 级；C/D 级文档与环境项待收口 |
| final | `final` | 由标签 `final` 指向（最终交付提交） | 补齐 exp4 全部过程交付物、截图、演示视频、实验报告；更新仓库 README 进度与测试数量口径；修复 FR-021 结果评语查看、FR-005 定时通知自动派发与角色权限矩阵（JUDGE/TEACHER/MEMBER/CAPTAIN）；学生账号与队内队长/队员身份解耦 | 后端全量 278 passed；前端 `tsc --noEmit` 0 错误、`pnpm build` 成功；浏览器角色路由守卫冒烟通过；报告与视频校验通过 | 无 A/B 级；遗留 C/D 级见 `06_defects.md` 与 `10_acceptance.md` |

---

## 回归摘要

- **v2**：新增 `PC-06` 校验后，原有聚合策略（MEAN / TRIMMED_MEAN / MEDIAN）、空集返回 0.0、ADVISORY 排除均未改变。
- **v3**：OP-01 保持评分过滤、聚合、排名、快照、修订号、审计与响应结构不变；OP-02 保持路由路径、组件映射、页面逻辑与接口不变。
- **final**：全量后端 278 passed（29 个测试文件），前端类型检查与构建通过，浏览器冒烟覆盖管理员/专家关键路由及角色路由守卫，交付物与报告完整性校验通过。
- 全程未引入新业务功能、未改命题与技术栈、未推送远端。

---

## 标签对应关系

```
ca3dc3e  baseline  docs: 完成实验三交付物与报告信息并补充实验四五资料
d02ba23  v1        feat: 提交实验四五原型基线
a279637  v2        fix: 补齐成绩汇总分值范围校验
d5e994f  v3        perf: 消除成绩汇总 N+1 并启用前端路由拆包
<final>  final     docs: 完成实验四五交付物与报告
```
