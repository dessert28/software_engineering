"""持久化后台任务队列与真实 OCR 引擎测试。"""

from __future__ import annotations

import shutil
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import (
    BackgroundJob,
    BlobObject,
    Competition,
    Enrollment,
    OcrTask,
    Submission,
    SubmissionVersion,
    Team,
)
from app.services import jobs
from app.services.job_handlers import OCR_EXTRACT, register_builtin_handlers
from app.services.storage import get_storage

def _make_png_with_text(tmp_path: Path, text: str) -> bytes:
    out = tmp_path / "scan.png"
    ps = (
        "Add-Type -AssemblyName System.Drawing; "
        "$bmp = New-Object System.Drawing.Bitmap(900,220); "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.Clear([System.Drawing.Color]::White); "
        "$font = New-Object System.Drawing.Font('Arial',34); "
        f"$g.DrawString('{text}', $font, [System.Drawing.Brushes]::Black, 20, 60); "
        f"$bmp.Save('{out}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
    return out.read_bytes()


async def _make_failed_ocr_scenario(
    file_bytes: bytes | None = None, original_name: str = "scan.pdf"
) -> dict[str, str]:
    register_builtin_handlers()
    async with SessionLocal() as session:
        comp = Competition(title="OCR 后台测试赛", state="DRAFT")
        session.add(comp)
        await session.flush()
        team = Team(competition_id=comp.id, name="OCR 测试队")
        session.add(team)
        await session.flush()
        enr = Enrollment(competition_id=comp.id, team_id=team.id, status="APPROVED")
        session.add(enr)
        await session.flush()
        sub = Submission(enrollment_id=enr.id, status="SUBMITTED")
        session.add(sub)
        await session.flush()
        data = file_bytes if file_bytes is not None else b"%PDF-1.4\n"
        ext = Path(original_name).suffix.lower() or ".bin"
        storage_key = f"ocr-job-{uuid.uuid4().hex}{ext}"
        md5, size = get_storage().put_bytes(storage_key, data)
        blob = (
            await session.execute(
                select(BlobObject).where(
                    BlobObject.md5 == md5, BlobObject.size_bytes == size
                )
            )
        ).scalar_one_or_none()
        if blob is None:
            blob = BlobObject(
                md5=md5,
                size_bytes=size,
                storage_key=storage_key,
                original_name=original_name,
                mime_type="image/png" if ext == ".png" else "application/pdf",
                ref_count=1,
            )
            session.add(blob)
            await session.flush()
        else:
            blob.ref_count += 1
            get_storage().delete(storage_key)
        version = SubmissionVersion(
            submission_id=sub.id,
            version_no=1,
            blob_id=blob.id,
            parse_status="OCR_REQUIRED",
            parsed_text=None,
        )
        session.add(version)
        await session.flush()
        sub.current_version_id = version.id
        task = OcrTask(
            version_id=version.id,
            competition_id=comp.id,
            submission_id=sub.id,
            status="PENDING",
            reason="扫描件需 OCR",
        )
        session.add(task)
        await session.flush()
        job = await jobs.enqueue(session, OCR_EXTRACT, {"ocr_task_id": task.id}, max_attempts=3)
        await session.commit()
        return {"task_id": task.id, "version_id": version.id, "job_id": job.id}


def _win_ocr_available() -> bool:
    return sys.platform == "win32" and shutil.which("powershell") is not None


async def test_queue_success_and_retry_via_service(client):
    register_builtin_handlers()

    async def ok_handler(session, payload, job):
        return {"echo": payload.get("x")}

    async def fail_handler(session, payload, job):
        raise RuntimeError("boom")

    jobs.register_handler("TEST_OK", ok_handler)
    jobs.register_handler("TEST_FAIL", fail_handler)

    async with SessionLocal() as session:
        await jobs.enqueue(session, "TEST_OK", {"x": 42})
        await jobs.enqueue(session, "TEST_FAIL", {}, max_attempts=2)
        await session.commit()

    async with SessionLocal() as session:
        processed = []
        for _ in range(3):
            job = await jobs.run_one(session, "test-worker")
            if job is None:
                break
            processed.append(job)
    statuses = {j.kind: j.status for j in processed}
    assert statuses["TEST_OK"] == "SUCCEEDED"
    assert statuses["TEST_FAIL"] == "PENDING"  # 第一次失败等待重试

    # 把失败任务的重试时间提前，再执行一次 -> FAILED
    async with SessionLocal() as session:
        job = (
            await session.execute(
                BackgroundJob.__table__.select().where(BackgroundJob.kind == "TEST_FAIL")
            )
        ).first()
        row = await session.get(BackgroundJob, job.id)
        row.run_after = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    async with SessionLocal() as session:
        failed_job = await jobs.run_one(session, "test-worker")
        assert failed_job is not None and failed_job.kind == "TEST_FAIL"
        assert failed_job.status == "FAILED"
        assert "boom" in (failed_job.last_error or "")
        assert failed_job.attempts == 2


async def test_jobs_api_list_run_once_and_retry(client, admin_headers):
    register_builtin_handlers()

    async def ok_handler(session, payload, job):
        return {"ok": True}

    jobs.register_handler("TEST_API_OK", ok_handler)
    async with SessionLocal() as session:
        ok = await jobs.enqueue(session, "TEST_API_OK", {})
        failed = BackgroundJob(
            id=str(uuid.uuid4()),
            kind="TEST_API_OK",
            payload_json="{}",
            status="FAILED",
            attempts=3,
            max_attempts=3,
            run_after=datetime.now(UTC),
            last_error="previous failure",
        )
        session.add(failed)
        await session.commit()
        failed_id = failed.id
        ok_id = ok.id

    listed = await client.get("/api/jobs", headers=admin_headers)
    assert listed.status_code == 200
    ids = {j["id"] for j in listed.json()}
    assert ok_id in ids and failed_id in ids

    denied = await client.get("/api/jobs", headers={"Authorization": ""})
    assert denied.status_code == 401

    retried = await client.post(
        f"/api/jobs/{failed_id}/retry",
        json={"note": "手动重试"},
        headers=admin_headers,
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "PENDING"
    assert retried.json()["attempts"] == 0

    run = await client.post(
        "/api/jobs/run-once", params={"max_jobs": 10}, headers=admin_headers
    )
    assert run.status_code == 200, run.text
    assert run.json()["processed"] >= 2

    jobs_after = await client.get(
        "/api/jobs", params={"kind": "TEST_API_OK", "status": "SUCCEEDED"}, headers=admin_headers
    )
    assert any(j["id"] == ok_id for j in jobs_after.json())


@pytest.mark.skipif(not _win_ocr_available(), reason="Windows 内置 OCR 仅在 Windows 可用")
async def test_worker_auto_ocr_pdf_and_manual_retry(
    client, admin_headers, monkeypatch, tmp_path
):
    png_bytes = _make_png_with_text(tmp_path, "HELLO OCR TEST 2026")
    scenario = await _make_failed_ocr_scenario(png_bytes, "scan.png")

    run = await client.post(
        "/api/jobs/run-once", params={"max_jobs": 10}, headers=admin_headers
    )
    assert run.status_code == 200, run.text
    assert any(
        j["id"] == scenario["job_id"] and j["status"] == "SUCCEEDED"
        for j in run.json()["jobs"]
    )

    async with SessionLocal() as session:
        version = await session.get(SubmissionVersion, scenario["version_id"])
        task = await session.get(OcrTask, scenario["task_id"])
        assert version is not None and task is not None
        assert version.parse_status == "PARSED"
        assert version.parse_method == "ocr"
        assert "HELLO" in (version.parsed_text or "").upper()
        assert task.status == "COMPLETED"
        assert task.engine == "win_ocr"
        assert "HELLO" in (task.extracted_text or "").upper()

    # 引擎禁用 -> 重试耗尽后任务失败，OcrTask 标记 FAILED
    scenario2 = await _make_failed_ocr_scenario(png_bytes, "scan.png")
    monkeypatch.setattr(settings, "ocr_engine", "disabled")
    for _ in range(3):
        async with SessionLocal() as session:
            job = await session.get(BackgroundJob, scenario2["job_id"])
            if job is not None:
                job.run_after = datetime.now(UTC) - timedelta(seconds=1)
                await session.commit()
        await client.post("/api/jobs/run-once", params={"max_jobs": 5}, headers=admin_headers)

    async with SessionLocal() as session:
        job = await session.get(BackgroundJob, scenario2["job_id"])
        task = await session.get(OcrTask, scenario2["task_id"])
        assert job is not None and job.status == "FAILED"
        assert "禁用" in (job.last_error or "")
        assert task is not None and task.status == "FAILED"
        assert "禁用" in (task.error_message or "")

    # 重新启用 OCR 引擎，调用 OCR 重试接口重新入队 -> 成功回填
    monkeypatch.setattr(settings, "ocr_engine", "win_ocr")
    retry = await client.post(
        f"/api/ocr-tasks/{scenario2['task_id']}/retry", headers=admin_headers
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] == "PENDING"

    run2 = await client.post(
        "/api/jobs/run-once", params={"max_jobs": 10}, headers=admin_headers
    )
    assert run2.status_code == 200
    assert any(j["kind"] == OCR_EXTRACT and j["status"] == "SUCCEEDED" for j in run2.json()["jobs"])

    async with SessionLocal() as session:
        version = await session.get(SubmissionVersion, scenario2["version_id"])
        task = await session.get(OcrTask, scenario2["task_id"])
        assert version is not None and version.parse_status == "PARSED"
        assert "HELLO" in (version.parsed_text or "").upper()
        assert task is not None and task.status == "COMPLETED"
        assert task.engine == "win_ocr"
