"""Alembic 迁移命令行封装。

用法：
    python scripts/migrate.py upgrade head
    python scripts/migrate.py downgrade -1
    python scripts/migrate.py current
    python scripts/migrate.py stamp head

可选 --url 覆盖数据库地址（默认使用 app.core.config.settings）。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Alembic migrations for mmcm backend")
    parser.add_argument("command", choices=["upgrade", "downgrade", "current", "history", "stamp"])
    parser.add_argument("revision", nargs="?", default="head")
    parser.add_argument("--url", default=None, help="同步数据库 URL，例如 sqlite:///./data/mmcm.db")
    args = parser.parse_args()

    if args.url:
        os.environ["ALEMBIC_DATABASE_URL"] = args.url

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))

    if args.command == "upgrade":
        command.upgrade(cfg, args.revision)
    elif args.command == "downgrade":
        command.downgrade(cfg, args.revision)
    elif args.command == "current":
        command.current(cfg)
    elif args.command == "history":
        command.history(cfg)
    elif args.command == "stamp":
        command.stamp(cfg, args.revision)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
