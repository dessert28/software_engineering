"""实验三 · exp3/src 代码骨架（AI 生成 + 人工逐类修正）。

对应 design_class_diagram.puml 的三层结构：
  model.py      领域实体与领域枚举（DAO/Entity 层的数据形态）
  dao.py        数据访问层接口与内存实现（演示用）
  services.py   服务层：RulesService / SubmissionService / ScoreService
  controllers.py 表现层：Controller 方法签名与转发
  selftest.py   契约自检脚本（python -m src.selftest）

真实可运行系统见 app/backend/；这里只保留与三个方法契约直接相关的骨架，
便于人工核对「契约 → 代码」的一致性。
"""
