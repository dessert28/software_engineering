"""Alembic 迁移测试：全新 SQLite 库执行 upgrade head 后表结构与 ORM metadata 一致。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db.migrations import upgrade_database
from app.db.session import Base


def _tables(db_path: Path) -> set[str]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        return {r[0] for r in rows}
    finally:
        conn.close()


def test_upgrade_head_creates_all_tables_and_is_idempotent(tmp_path: Path):
    db_path = tmp_path / "migration-test.db"
    url = f"sqlite:///{db_path.as_posix()}"

    upgrade_database(url)
    upgrade_database(url)  # 重复执行应无副作用

    tables = _tables(db_path)
    assert "alembic_version" in tables
    expected = set(Base.metadata.tables.keys())
    assert expected <= tables, f"迁移缺少表：{sorted(expected - tables)}"

    conn = sqlite3.connect(db_path)
    try:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        assert version is not None and version[0]
        # 关键新增列与表必须由迁移创建
        columns = {row[1] for row in conn.execute("PRAGMA table_info(submission_versions)")}
        assert {"parse_status", "parse_method", "parsed_text"} <= columns
        columns = {row[1] for row in conn.execute("PRAGMA table_info(notifications)")}
        assert "scheduled_at" in columns
        assert "ocr_tasks" in tables
        assert "result_revisions" in tables
        assert "appeal_attachments" in tables
    finally:
        conn.close()
