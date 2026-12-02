r"""开发库结构修补脚本（仅 SQLite 初版使用）。

`Base.metadata.create_all` 只建表、不改表。老库遇到新增列会报
`no such column: xxx`，这个脚本把缺失的列补上（ALTER TABLE ADD COLUMN），
幂等、不删数据、不改已有列。

生产环境请改用 Alembic 迁移，本脚本只服务于「单机 SQLite 初版」。

用法::

    cd app/backend
    .\.venv\Scripts\python.exe scripts\repair_schema.py
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import Boolean, DateTime, Float, Integer, Numeric, String, Text  # noqa: E402

import app.models  # noqa: F401,E402  # 注册全部模型
from app.core.config import settings  # noqa: E402
from app.db.session import Base  # noqa: E402


def _ddl_type(column) -> str:
    t = column.type
    if isinstance(t, Text):
        return "TEXT"
    if isinstance(t, String):
        return f"VARCHAR({t.length})" if getattr(t, "length", None) else "VARCHAR(255)"
    if isinstance(t, Boolean):
        return "BOOLEAN"
    if isinstance(t, Integer):
        return "INTEGER"
    if isinstance(t, (Float, Numeric)):
        return "FLOAT"
    if isinstance(t, DateTime):
        return "DATETIME"
    return "TEXT"


def _literal_default(column) -> str | None:
    default = column.default
    if default is None or not getattr(default, "is_scalar", False):
        return None
    value = default.arg
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("'", "''")
        return f"'{escaped}'"
    return None


def _sqlite_path() -> Path:
    url = settings.resolved_database_url
    if not url.startswith("sqlite"):
        raise SystemExit(f"只支持 SQLite 开发库，当前 DATABASE_URL={url}")
    _, _, tail = url.partition(":///")
    return Path(tail)


def repair(path: Path) -> list[str]:
    actions: list[str] = []
    conn = sqlite3.connect(path)
    try:
        for table_name, table in Base.metadata.tables.items():
            existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})")}
            if not existing:
                actions.append(f"[skip] {table_name}: 表不存在，请让应用先 create_all")
                continue
            for column in table.columns:
                if column.name in existing:
                    continue
                ddl = f"ALTER TABLE {table_name} ADD COLUMN {column.name} {_ddl_type(column)}"
                default = _literal_default(column)
                if default is not None:
                    ddl += f" DEFAULT {default}"
                elif not column.nullable:
                    # 老库补非空列时放宽为可空，避免已有行插入失败
                    actions.append(
                        f"[warn] {table_name}.{column.name} 非空但无默认值，已按可空列添加"
                    )
                conn.execute(ddl)
                actions.append(f"[add ] {table_name}.{column.name} {_ddl_type(column)}")
        conn.commit()
    finally:
        conn.close()
    return actions


def main() -> None:
    path = _sqlite_path()
    if not path.exists():
        raise SystemExit(f"开发库不存在：{path}")
    print(f"检查开发库：{path}")
    actions = repair(path)
    if not actions:
        print("结构已与模型一致，无需修补。")
        return
    for line in actions:
        print(" ", line)
    print(f"完成，共 {len(actions)} 条变更。")


if __name__ == "__main__":
    main()
