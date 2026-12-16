"""Alembic 运行环境。

数据库地址优先级：
1. 环境变量 ALEMBIC_DATABASE_URL
2. alembic Config 中已设置的 sqlalchemy.url（测试/命令行 -x 覆盖）
3. app.core.config.settings.resolved_database_url（默认，与运行时一致）
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import app.models  # noqa: F401  确保所有表注册到 Base.metadata
from app.core.config import settings
from app.db.session import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _sync_url(url: str) -> str:
    """把应用的异步驱动 URL 转成 Alembic 可用的同步驱动 URL。"""
    if url.startswith("sqlite+aiosqlite:///"):
        return "sqlite:///" + url.split(":///", 1)[1]
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql+psycopg://" + url.split("://", 1)[1]
    return url


def _resolve_url() -> str:
    env_url = os.environ.get("ALEMBIC_DATABASE_URL")
    if env_url:
        return _sync_url(env_url)
    x_args = context.get_x_argument(as_dictionary=True)
    if x_args.get("url"):
        return _sync_url(x_args["url"])
    cfg_url = config.get_main_option("sqlalchemy.url")
    if cfg_url:
        return _sync_url(cfg_url)
    return _sync_url(settings.resolved_database_url)


def run_migrations_offline() -> None:
    url = _resolve_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _resolve_url()
    config.set_main_option("sqlalchemy.url", url)
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        future=True,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=url.startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
