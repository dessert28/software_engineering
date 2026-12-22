"""路由：论文库（按赛事分类收集论文 + 同一赛事全部论文一起评级并给出每篇结果）。

- 赛事档案自 2027 年起每年 5 类：校预赛6月 / 校决赛6月 / 国赛9月 / 国赛决赛10月 / 美赛1月；
- 论文上传到对应赛事入库（原文件 + 解析正文），按赛事分类管理；
- 批量评级对赛事内全部论文逐篇调用 4 个一级 / 11 个二级指标标准（当前模型或 L1 规则兜底），
  返回每篇论文的总分、质量等级、4 个一级指标与 11 个二级指标证据，并支持查看单篇详情、删除。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import AuditAction, ParseStatus, Role
from app.core.deps import require_roles
from app.db.session import get_session
from app.models import (
    PaperLibraryAssessment,
    PaperLibraryEvent,
    PaperLibraryPaper,
    User,
)
from app.services import audit, paper_library
from app.services.document_parse import parse_document
from app.services.storage import get_storage

router = APIRouter(prefix="/paper-library", tags=["论文库"])
_admin = require_roles(Role.ADMIN)
_ALLOWED_EXT = {".md", ".markdown", ".txt", ".pdf", ".docx", ".doc"}


# ───────────────────── 响应 schema ─────────────────────
class LibraryEventOut(BaseModel):
    id: str
    year: int
    code: str
    name: str
    month: int
    sort_order: int
    title: str
    paper_count: int
    assessed_count: int
    # 对应的业务赛事 id（学生报名/提交、教师校审、专家评阅都在该赛事下进行）
    competition_id: str | None = None


class GroupScoreOut(BaseModel):
    key: str
    label: str
    weight: float
    score: float


class EvidenceOut(BaseModel):
    page: int
    quote: str


class IndicatorOut(BaseModel):
    key: str
    label: str
    group_key: str
    group_label: str
    weight: float
    score: float
    evidence: list[EvidenceOut] = Field(default_factory=list)


class RiskFlagOut(BaseModel):
    code: str
    detail: str


class AssessmentSummaryOut(BaseModel):
    id: str
    model_id: str
    prompt_version: str
    status: str
    evaluation_level: str
    total_score: float | None = None
    grade: str | None = None
    confidence: float | None = None
    groups: list[GroupScoreOut] = Field(default_factory=list)
    assessed_at: datetime | None = None
    level_reason: str | None = None
    error_message: str | None = None


class AssessmentDetailOut(AssessmentSummaryOut):
    indicators: list[IndicatorOut] = Field(default_factory=list)
    ai_trace: dict[str, Any] = Field(default_factory=dict)
    logic_fault: dict[str, Any] = Field(default_factory=dict)
    risk_flags: list[RiskFlagOut] = Field(default_factory=list)
    features: dict[str, Any] = Field(default_factory=dict)
    authority: str


class PaperOut(BaseModel):
    id: str
    event_id: str
    title: str
    original_name: str
    size_bytes: int
    mime_type: str | None = None
    parse_status: str
    parse_method: str | None = None
    parse_reason: str | None = None
    parsed_chars: int = 0
    created_at: datetime
    latest_assessment: AssessmentSummaryOut | None = None


class PaperDetailOut(BaseModel):
    id: str
    event_id: str
    event_title: str
    title: str
    original_name: str
    size_bytes: int
    mime_type: str | None = None
    parse_status: str
    parse_method: str | None = None
    parse_reason: str | None = None
    parsed_chars: int = 0
    created_at: datetime
    assessment: AssessmentDetailOut | None = None


class BatchAssessOut(BaseModel):
    event_id: str
    event_title: str
    total: int
    newly_assessed: int
    reused: int
    failed: int
    papers: list[PaperOut] = Field(default_factory=list)


class DeleteOut(BaseModel):
    deleted: bool = True


# ───────────────────── 整形工具 ─────────────────────
def _json_or(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return fallback
    if isinstance(fallback, list) and not isinstance(data, list):
        return fallback
    if isinstance(fallback, dict) and not isinstance(data, dict):
        return fallback
    return data


def _summary_out(row: PaperLibraryAssessment) -> AssessmentSummaryOut:
    return AssessmentSummaryOut(
        id=row.id,
        model_id=row.model_id,
        prompt_version=row.prompt_version,
        status=row.status,
        evaluation_level=row.evaluation_level,
        total_score=row.total_score,
        grade=row.grade,
        confidence=row.confidence,
        groups=_json_or(row.groups_json, []),
        assessed_at=row.assessed_at,
        level_reason=row.level_reason,
        error_message=row.error_message,
    )


def _detail_out(row: PaperLibraryAssessment) -> AssessmentDetailOut:
    summary = _summary_out(row)
    return AssessmentDetailOut(
        **summary.model_dump(),
        indicators=_json_or(row.indicators_json, []),
        ai_trace=_json_or(row.ai_trace_json, {}),
        logic_fault=_json_or(row.logic_fault_json, {}),
        risk_flags=_json_or(row.risk_flags_json, []),
        features=_json_or(row.features_json, {}),
        authority=row.authority,
    )


def _paper_out(
    paper: PaperLibraryPaper, assessment: PaperLibraryAssessment | None
) -> PaperOut:
    return PaperOut(
        id=paper.id,
        event_id=paper.event_id,
        title=paper.title,
        original_name=paper.original_name,
        size_bytes=paper.size_bytes,
        mime_type=paper.mime_type,
        parse_status=paper.parse_status,
        parse_method=paper.parse_method,
        parse_reason=paper.parse_reason,
        parsed_chars=len(paper.parsed_text or ""),
        created_at=paper.created_at,
        latest_assessment=_summary_out(assessment) if assessment else None,
    )


async def _event_or_404(session: AsyncSession, event_id: str) -> PaperLibraryEvent:
    event = await session.get(PaperLibraryEvent, event_id)
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "论文库赛事不存在")
    return event


async def _paper_or_404(session: AsyncSession, paper_id: str) -> PaperLibraryPaper:
    paper = await session.get(PaperLibraryPaper, paper_id)
    if paper is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "论文不存在")
    return paper


async def _event_papers(
    session: AsyncSession, event_id: str
) -> list[PaperOut]:
    papers = list(
        (
            await session.execute(
                select(PaperLibraryPaper)
                .where(PaperLibraryPaper.event_id == event_id)
                .order_by(PaperLibraryPaper.created_at, PaperLibraryPaper.id)
            )
        )
        .scalars()
        .all()
    )
    latest = await paper_library.latest_assessments(session, [p.id for p in papers])
    return [_paper_out(paper, latest.get(paper.id)) for paper in papers]


# ───────────────────── 1. 赛事分类 ─────────────────────
@router.get(
    "/events",
    response_model=list[LibraryEventOut],
    summary="论文库赛事分类（2027 年起每年 5 类，管理员）",
)
async def list_library_events(
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[LibraryEventOut]:
    events = await paper_library.ensure_events(session)
    paper_counts, assessed_counts = await paper_library.event_counts(session)
    return [
        LibraryEventOut(
            id=event.id,
            year=event.year,
            code=event.code,
            name=event.name,
            month=event.month,
            sort_order=event.sort_order,
            title=paper_library.event_title(event),
            paper_count=paper_counts.get(event.id, 0),
            assessed_count=assessed_counts.get(event.id, 0),
            competition_id=event.competition_id,
        )
        for event in events
    ]


# ───────────────────── 2. 上传论文到对应赛事 ─────────────────────
@router.post(
    "/events/{event_id}/papers",
    response_model=PaperOut,
    status_code=status.HTTP_201_CREATED,
    summary="上传论文到指定赛事入库（管理员）",
)
async def upload_library_paper(
    event_id: str,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> PaperOut:
    event = await _event_or_404(session, event_id)
    filename = file.filename or "paper.txt"
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_EXT:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "仅支持 .md/.txt/.docx/.doc/.pdf 论文文件",
        )
    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "文件为空")
    if len(raw) > settings.max_upload_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"文件超过上限 {settings.max_upload_bytes // (1024 * 1024)} MB",
        )

    md5 = hashlib.md5(raw, usedforsecurity=False).hexdigest()
    duplicate = (
        await session.execute(
            select(PaperLibraryPaper.id).where(
                PaperLibraryPaper.event_id == event.id,
                PaperLibraryPaper.md5 == md5,
            )
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "该赛事已收录相同内容的论文（MD5 重复）")

    storage = get_storage()
    storage_key = f"paper-library/{event.id}/{uuid.uuid4().hex}{ext}"
    storage.put_bytes(storage_key, raw)
    try:
        parsed = await asyncio.to_thread(
            parse_document, storage.path_of(storage_key), filename
        )
    except Exception as exc:
        storage.delete(storage_key)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, f"文档解析失败：{exc}"
        ) from None

    paper = PaperLibraryPaper(
        event_id=event.id,
        title=(title or Path(filename).stem or "未命名论文").strip()[:200],
        original_name=filename[:255],
        storage_key=storage_key,
        md5=md5,
        size_bytes=len(raw),
        mime_type=file.content_type,
        parse_status=parsed.status,
        parse_method=parsed.method,
        parse_reason=parsed.reason,
        parsed_text=parsed.text if parsed.status == ParseStatus.PARSED.value else None,
        uploaded_by=admin.id,
    )
    session.add(paper)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="PaperLibraryPaper",
        object_id=paper.id,
        actor=admin,
        after={
            "event": paper_library.event_title(event),
            "title": paper.title,
            "original_name": filename,
            "md5": md5,
            "size_bytes": len(raw),
            "parse_status": parsed.status,
        },
        reason="论文库上传论文",
    )
    await session.flush()
    return _paper_out(paper, None)


# ───────────────────── 3. 赛事论文列表 ─────────────────────
@router.get(
    "/events/{event_id}/papers",
    response_model=list[PaperOut],
    summary="某赛事全部论文及每篇最新评级摘要（管理员）",
)
async def list_library_papers(
    event_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[PaperOut]:
    await _event_or_404(session, event_id)
    return await _event_papers(session, event_id)


# ───────────────────── 4. 同一赛事全部论文一起评级 ─────────────────────
@router.post(
    "/events/{event_id}/assess",
    response_model=BatchAssessOut,
    summary="同一赛事全部论文批量评级并给出每篇结果（管理员）",
)
async def assess_library_event(
    event_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> BatchAssessOut:
    event = await _event_or_404(session, event_id)
    stats = await paper_library.assess_event_papers(session, event, admin)
    papers = await _event_papers(session, event_id)
    return BatchAssessOut(
        event_id=event.id,
        event_title=paper_library.event_title(event),
        total=stats["total"],
        newly_assessed=stats["newly_assessed"],
        reused=stats["reused"],
        failed=stats["failed"],
        papers=papers,
    )


# ───────────────────── 5. 单篇论文评级详情 ─────────────────────
@router.get(
    "/papers/{paper_id}",
    response_model=PaperDetailOut,
    summary="单篇论文与完整评级结果（管理员）",
)
async def get_library_paper(
    paper_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> PaperDetailOut:
    paper = await _paper_or_404(session, paper_id)
    event = await session.get(PaperLibraryEvent, paper.event_id)
    latest = await paper_library.latest_assessments(session, [paper.id])
    assessment = latest.get(paper.id)
    return PaperDetailOut(
        id=paper.id,
        event_id=paper.event_id,
        event_title=paper_library.event_title(event) if event else "",
        title=paper.title,
        original_name=paper.original_name,
        size_bytes=paper.size_bytes,
        mime_type=paper.mime_type,
        parse_status=paper.parse_status,
        parse_method=paper.parse_method,
        parse_reason=paper.parse_reason,
        parsed_chars=len(paper.parsed_text or ""),
        created_at=paper.created_at,
        assessment=_detail_out(assessment) if assessment else None,
    )


# ───────────────────── 6. 删除论文（分类管理）─────────────────────
@router.delete(
    "/papers/{paper_id}",
    response_model=DeleteOut,
    summary="删除论文及其评级留档（管理员）",
)
async def delete_library_paper(
    paper_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> DeleteOut:
    paper = await _paper_or_404(session, paper_id)
    event = await session.get(PaperLibraryEvent, paper.event_id)
    assessments = list(
        (
            await session.execute(
                select(PaperLibraryAssessment).where(
                    PaperLibraryAssessment.paper_id == paper.id
                )
            )
        )
        .scalars()
        .all()
    )
    for row in assessments:
        await session.delete(row)
    await audit.record(
        session,
        action=AuditAction.DELETE,
        object_type="PaperLibraryPaper",
        object_id=paper.id,
        actor=admin,
        before={
            "event": paper_library.event_title(event) if event else "",
            "title": paper.title,
            "original_name": paper.original_name,
            "md5": paper.md5,
        },
        reason="论文库删除论文",
    )
    storage_key = paper.storage_key
    await session.delete(paper)
    await session.flush()
    get_storage().delete(storage_key)
    return DeleteOut(deleted=True)
