# exp3/src · 代码骨架（AI 生成 + 人工修正）

## 定位

本目录是实验三第 5 项交付物，对应 Word 报告 6.1「代码骨架」。它**只包含与三个方法契约直接相关的三层骨架**，用于演示「设计类图 → 代码 → 契约」的对齐关系；完整可运行系统见 `app/backend/`（FastAPI + SQLAlchemy async + Celery），前端见 `app/frontend/`。

| 文件 | 层次 | 说明 |
|---|---|---|
| `model.py` | Entity / DAO 数据形态 | 枚举、状态迁移表、实体最小字段、DTO |
| `dao.py` | 数据访问层 | DAO Protocol + 内存演示实现 |
| `services.py` | 服务层 | `RulesService` / `SubmissionService` / `ScoreService` |
| `controllers.py` | 表现层（MVC） | Controller 方法签名与转发 |
| `selftest.py` | 验证 | 三个核心契约的可执行自检 |

## 运行

在本实验目录（`exp3-OOD架构与MVP/`）下执行：

```bash
python -m src.selftest
```

预期输出：三个契约共 21 项检查全部 `[OK]`，末尾输出「全部通过（3 个核心契约」。

## 人工修正记录

1. AI 初稿把「强制归档缺少原因」与「非法迁移」合并为同一个 409；人工按实验二类规约与现有代码改为 **400（缺原因）/ 409（非法迁移）** 分开处理。
2. AI 初稿把 `operator` 参数漏在 Controller 层；人工补齐 `operator_role` 透传，保证 403 权限边界在 Service 层统一校验。
3. `ScoreService.aggregate` 保持与现有实现一致：**不在此处二次校验** `total_score ∈ [0,100]`；该不一致已登记在 `code_vs_contract.md`，计划在实验四补防御性断言与单测，本实验不擅自改动口径。
4. `MaterialRef` 在实验二初始类图中缺失，本次已补入 `design_class_diagram.puml`；代码侧以 `ReviewTask.material_ref` 字段实现，不向专家暴露真实队伍身份。
