"""数据库引擎与会话。

同步 SQLite 与 async 引擎的取舍：
- 初版 DATABASE_URL 指向 SQLite（aiosqlite），换 PostgreSQL 只改 URL。
- SQLite 下启用 WAL 与 busy_timeout，降低并发写锁冲突。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import Boolean, DateTime, Float, Integer, Numeric, String, Text, event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    # 首次运行前把库目录和上传目录建好，否则 SQLite 会直接报
    # "unable to open database file"。
    settings.ensure_dirs()

    kwargs: dict[str, object] = {"echo": False, "future": True}
    if settings.is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    engine = create_async_engine(settings.resolved_database_url, **kwargs)

    if settings.is_sqlite:

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - 驱动回调
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

    return engine


engine = _make_engine()
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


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


def ensure_sqlite_columns(sync_conn) -> list[str]:
    """SQLite 初版兼容：为已有表补齐新增列（幂等，等价于 repair_schema）。"""
    if not settings.is_sqlite:
        return []
    added: list[str] = []
    for table_name, table in Base.metadata.tables.items():
        rows = sync_conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
        existing = {row[1] for row in rows}
        if not existing:
            continue
        for column in table.columns:
            if column.name in existing:
                continue
            ddl = f"ALTER TABLE {table_name} ADD COLUMN {column.name} {_ddl_type(column)}"
            default = _literal_default(column)
            if default is not None:
                ddl += f" DEFAULT {default}"
            sync_conn.execute(text(ddl))
            added.append(f"{table_name}.{column.name}")
    return added


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
