"""内置后台任务处理器：OCR 自动识别回填（上传/重试时入队）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import AuditAction, OcrStatus, ParseStatus
from app.models import BackgroundJob, BlobObject, OcrTask, SubmissionVersion
from app.services import audit
from app.services.document_parse import MAX_PARSED_CHARS
from app.services.jobs import register_failure_handler, register_handler
from app.services.ocr_engine import extract_text_from_document
from app.services.storage import get_storage

OCR_EXTRACT = "OCR_EXTRACT"


async def handle_ocr_extract(
    session: AsyncSession, payload: dict, job: BackgroundJob
) -> dict:
    task_id = payload.get("ocr_task_id")
    if not task_id:
        raise RuntimeError("OCR 任务缺少 ocr_task_id")
    task = await session.get(OcrTask, str(task_id))
    if task is None:
        return {"skipped": "task_not_found"}
    if task.status != OcrStatus.PENDING.value:
        return {"skipped": f"task_status_{task.status}"}
    version = await session.get(SubmissionVersion, task.version_id)
    if version is None:
        raise RuntimeError("OCR 任务关联版本不存在")
    blob = await session.get(BlobObject, version.blob_id)
    if blob is None:
        raise RuntimeError("OCR 任务关联文件对象不存在")
    path = get_storage().path_of(blob.storage_key)
    if not await asyncio.to_thread(path.is_file):
        raise RuntimeError("OCR 源文件不存在于存储中")

    text, engine = await extract_text_from_document(path, blob.original_name)
    text = (text or "").strip()
    if len(text) < int(settings.ocr_min_chars):
        raise RuntimeError("OCR 未识别出有效文本（结果为空或过短）")

    now = datetime.now(UTC)
    stored = text[:MAX_PARSED_CHARS]
    task.status = OcrStatus.COMPLETED.value
    task.extracted_text = stored
    task.error_message = None
    task.engine = engine
    task.handled_by = None
    task.handled_at = now
    version.parsed_text = stored
    version.parse_status = ParseStatus.PARSED.value
    version.parse_method = "ocr"
    await audit.record(
        session,
        action=AuditAction.OCR,
        object_type="OcrTask",
        object_id=task.id,
        after={"status": task.status, "engine": engine, "chars": len(stored)},
        reason="后台 OCR 自动识别回填",
    )
    return {"chars": len(stored), "engine": engine}


async def on_ocr_final_failure(
    session: AsyncSession, payload: dict, error: str
) -> None:
    task_id = payload.get("ocr_task_id")
    if not task_id:
        return
    task = await session.get(OcrTask, str(task_id))
    if task is None or task.status != OcrStatus.PENDING.value:
        return
    task.status = OcrStatus.FAILED.value
    task.error_message = error[:500]
    task.handled_at = datetime.now(UTC)
    await audit.record(
        session,
        action=AuditAction.OCR,
        object_type="OcrTask",
        object_id=task.id,
        after={"status": task.status, "error": task.error_message},
        reason="后台 OCR 自动识别失败",
    )


def register_builtin_handlers() -> None:
    register_handler(OCR_EXTRACT, handle_ocr_extract)
    register_failure_handler(OCR_EXTRACT, on_ocr_final_failure)
