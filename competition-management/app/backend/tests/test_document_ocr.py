"""文档解析与 OCR 队列测试：DOCX/PDF 正文提取、版本解析状态、OCR 回填/失败/重试。"""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta

from app.core.constants import CompetitionState
from tests.test_flow import _create_competition, _transition


def make_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        escaped = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        zf.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>"
                + escaped
                + "</w:t></w:r></w:p></w:body></w:document>"
            ),
        )
    return buf.getvalue()


def make_pdf(text: str) -> bytes:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content = f"BT /F1 12 Tf 72 720 Td ({esc(text)}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length "
        + str(len(content)).encode()
        + b" >>\nstream\n"
        + content
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(out)


async def _prepare_submission(client, admin_headers, captain_headers, title: str):
    now = datetime.now(UTC)
    comp_id = await _create_competition(
        client,
        admin_headers,
        title=title,
        submission_opens_at=(now - timedelta(hours=1)).isoformat(),
        submission_closes_at=(now + timedelta(days=2)).isoformat(),
    )
    assert (await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")).status_code == 200
    team_id = (
        await client.post(
            "/api/teams",
            json={"competition_id": comp_id, "name": f"{title}队", "school": "浙江树人学院"},
            headers=captain_headers,
        )
    ).json()["id"]
    enr_id = (
        await client.post(
            "/api/enrollments",
            json={"competition_id": comp_id, "team_id": team_id},
            headers=captain_headers,
        )
    ).json()["id"]
    await client.post(
        f"/api/enrollments/{enr_id}/review",
        json={"status": "APPROVED"},
        headers=admin_headers,
    )
    for target in (
        CompetitionState.REGISTRATION_CLOSED.value,
        CompetitionState.QUALIFICATION_REVIEW.value,
        CompetitionState.RUNNING.value,
        CompetitionState.SUBMISSION_OPEN.value,
    ):
        assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200
    sub_id = (
        await client.post(f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers)
    ).json()["id"]
    return comp_id, sub_id


async def test_docx_and_pdf_text_extraction_sets_parse_status(
    client, admin_headers, captain_headers
):
    comp_id, sub_id = await _prepare_submission(client, admin_headers, captain_headers, "解析测试赛")

    docx_resp = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={
            "file": (
                "paper.docx",
                make_docx("摘要：本文建立数学建模组合预测模型，并完成求解与检验。" * 5),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers=captain_headers,
    )
    assert docx_resp.status_code == 201, docx_resp.text
    assert docx_resp.json()["parse_status"] == "PARSED"
    assert docx_resp.json()["parse_method"] == "docx"
    assert docx_resp.json()["parsed_chars"] > 10

    pdf_resp = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={
            "file": (
                "paper.pdf",
                make_pdf(
                    "This is a long PDF text with enough characters for extraction testing of our document parser service."
                ),
                "application/pdf",
            )
        },
        headers=captain_headers,
    )
    assert pdf_resp.status_code == 201, pdf_resp.text
    assert pdf_resp.json()["parse_status"] == "PARSED"
    assert pdf_resp.json()["parse_method"] == "pdf"
    assert pdf_resp.json()["parsed_chars"] > 50

    tasks = await client.get(
        "/api/ocr-tasks", params={"competition_id": comp_id}, headers=admin_headers
    )
    assert tasks.status_code == 200
    assert tasks.json() == []


async def test_scanned_pdf_queues_ocr_and_complete_updates_version(
    client, admin_headers, captain_headers
):
    comp_id, sub_id = await _prepare_submission(client, admin_headers, captain_headers, "OCR 队列赛")

    scan = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("scan.pdf", make_pdf(""), "application/pdf")},
        headers=captain_headers,
    )
    assert scan.status_code == 201, scan.text
    assert scan.json()["parse_status"] == "OCR_REQUIRED"
    version_id = scan.json()["id"]

    forbidden = await client.get("/api/ocr-tasks", headers=captain_headers)
    assert forbidden.status_code == 403

    queue = await client.get(
        "/api/ocr-tasks",
        params={"competition_id": comp_id, "status": "PENDING"},
        headers=admin_headers,
    )
    assert queue.status_code == 200, queue.text
    rows = queue.json()
    assert len(rows) == 1
    task = rows[0]
    assert task["version_id"] == version_id
    assert task["status"] == "PENDING"
    assert task["file_name"] == "scan.pdf"
    assert task["version_no"] == 1

    ocr_text = "摘要：这是通过 OCR 回填的扫描件正文，包含模型假设、求解过程与结果分析。" * 3
    completed = await client.post(
        f"/api/ocr-tasks/{task['id']}/complete",
        json={"text": ocr_text},
        headers=admin_headers,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "COMPLETED"
    assert completed.json()["extracted_chars"] == len(ocr_text)

    sub = await client.get(f"/api/submissions/{sub_id}", headers=captain_headers)
    v = [x for x in sub.json()["versions"] if x["id"] == version_id][0]
    assert v["parse_status"] == "PARSED"
    assert v["parse_method"] == "ocr"
    assert v["parsed_chars"] == len(ocr_text)

    again = await client.post(
        f"/api/ocr-tasks/{task['id']}/complete",
        json={"text": ocr_text},
        headers=admin_headers,
    )
    assert again.status_code == 409


async def test_ocr_fail_retry_and_legacy_doc(client, admin_headers, captain_headers):
    comp_id, sub_id = await _prepare_submission(client, admin_headers, captain_headers, "OCR 重试赛")

    legacy = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("old.doc", b"legacy binary doc", "application/msword")},
        headers=captain_headers,
    )
    assert legacy.status_code == 201, legacy.text
    assert legacy.json()["parse_status"] == "OCR_REQUIRED"
    assert legacy.json()["parse_method"] == "legacy-doc"
    version_id = legacy.json()["id"]

    queue = (
        await client.get(
            "/api/ocr-tasks",
            params={"competition_id": comp_id},
            headers=admin_headers,
        )
    ).json()
    task_id = [r for r in queue if r["version_id"] == version_id][0]["id"]

    failed = await client.post(
        f"/api/ocr-tasks/{task_id}/fail",
        json={"error": "扫描清晰度不足，OCR 引擎无法识别"},
        headers=admin_headers,
    )
    assert failed.status_code == 200, failed.text
    assert failed.json()["status"] == "FAILED"
    assert failed.json()["error_message"].startswith("扫描清晰度")

    retried = await client.post(f"/api/ocr-tasks/{task_id}/retry", headers=admin_headers)
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "PENDING"
    assert retried.json()["error_message"] is None

    ok = await client.post(
        f"/api/ocr-tasks/{task_id}/complete",
        json={"text": "人工核对后补录的正文内容，满足最小长度要求。"},
        headers=admin_headers,
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "COMPLETED"

    logs = await client.get(
        "/api/audit", params={"object_id": task_id, "action": "OCR"}, headers=admin_headers
    )
    assert len(logs.json()) >= 3  # fail + retry + complete
