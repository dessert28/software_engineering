"""Alembic 迁移的程序化入口（供启动流程与测试复用）。"""

from __future__ import annotations

from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _config(url: str | None = None):
    from alembic.config import Config

    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    if url:
        cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def upgrade_database(url: str | None = None) -> None:
    from alembic import command

    command.upgrade(_config(url), "head")


def stamp_database(revision: str = "head", url: str | None = None) -> None:
    from alembic import command

    command.stamp(_config(url), revision)
