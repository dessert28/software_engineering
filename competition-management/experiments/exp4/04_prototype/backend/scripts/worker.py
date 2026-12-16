"""后台任务 worker：消费 background_jobs 队列（OCR 识别等）。

用法：
    python scripts/worker.py                 # 常驻轮询
    python scripts/worker.py --once          # 只处理当前可执行任务后退出
    python scripts/worker.py --max-jobs 10   # 最多处理 10 个任务后退出
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services import jobs  # noqa: E402
from app.services.job_handlers import register_builtin_handlers  # noqa: E402

logger = logging.getLogger("mmcm.worker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


async def main() -> int:
    parser = argparse.ArgumentParser(description="MMCM background job worker")
    parser.add_argument("--once", action="store_true", help="处理完当前队列后退出")
    parser.add_argument("--max-jobs", type=int, default=0, help="最多处理多少个任务后退出（0 不限）")
    parser.add_argument("--poll", type=float, default=settings.worker_poll_seconds, help="空队列轮询间隔秒")
    args = parser.parse_args()

    register_builtin_handlers()
    worker_id = f"{os.getpid()}-{os.getlogin() if hasattr(os, 'getlogin') else 'worker'}"
    processed = 0
    while True:
        async with SessionLocal() as session:
            job = await jobs.run_one(session, worker_id=f"{worker_id}-{processed}")
        if job is None:
            if args.once or (args.max_jobs and processed >= args.max_jobs):
                break
            await asyncio.sleep(max(0.1, args.poll))
            continue
        processed += 1
        logger.info(
            "job id=%s kind=%s status=%s attempts=%s error=%s",
            job.id,
            job.kind,
            job.status,
            job.attempts,
            job.last_error,
        )
        if args.once or (args.max_jobs and processed >= args.max_jobs):
            break
    logger.info("worker exit, processed=%s", processed)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
