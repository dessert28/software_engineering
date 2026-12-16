"""路由：数据导出与赛事归档（FR-025）。

导出内容即时生成并存进 ExportJob.content，列表/摘要接口不回吐完整内容；
归档会把赛事全量数据序列化为不可变 JSON 快照写入存储，并把赛事推进到 ARCHIVED，
本模块不提供任何修改归档赛事数据的接口。
"""

from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
import zipfile
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import (
    FORCE_ARCHIVE_SOURCES,
    AuditAction,
    CompetitionState,
    ExportStatus,
    Role,
)
from app.core.deps import get_current_user, require_roles
from app.db.session import get_session
from app.models import (
    Appeal,
    ArchiveRecord,
    AuditLog,
    BlobObject,
    Competition,
    CompetitionResult,
    Enrollment,
    ExportJob,
    ReviewTask,
    ScoreRecord,
    Submission,
    SubmissionVersion,
    Team,
    TeamMember,
    User,
)
from app.services import audit
from app.services.storage import get_storage

router = APIRouter(tags=["导出与归档"])

_admin = require_roles(Role.ADMIN)

ALLOWED_DATA_KINDS = frozenset(
    {"ENROLLMENTS", "TEAMS", "SUBMISSIONS", "REVIEWS", "RESULTS", "AUDIT", "ALL"}
)
ALLOWED_EXPORT_FORMATS = frozenset({"CSV", "JSON", "ZIP"})

# 每种数据的列顺序固定，空结果集也能产出带表头的 CSV。
FIELDS_BY_KIND: dict[str, tuple[str, ...]] = {
    "ENROLLMENTS": (
        "id",
        "competition_id",
        "team_id",
        "status",
        "review_comment",
        "reviewed_by",
        "created_at",
    ),
    "TEAMS": ("id", "competition_id", "name", "school", "invite_code", "created_at"),
    "SUBMISSIONS": (
        "id",
        "enrollment_id",
        "status",
        "current_version_id",
        "submitted_at",
        "created_at",
    ),
    "REVIEWS": (
        "id",
        "competition_id",
        "submission_id",
        "reviewer_id",
        "status",
        "material_ref",
        "created_at",
    ),
    "RESULTS": (
        "id",
        "competition_id",
        "team_id",
        "team_name",
        "final_score",
        "rank",
        "award",
        "status",
        "review_count",
        "published_at",
        "created_at",
    ),
    "AUDIT": (
        "id",
        "action",
        "object_type",
        "object_id",
        "actor_email",
        "reason",
        "created_at",
    ),
}


# ─────────────── 本地 schema ───────────────
class ExportCreate(BaseModel):
    data_kind: str
    export_format: str = "CSV"


class ExportSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    competition_id: str
    data_kind: str
    export_format: str
    row_count: int
    status: str
    created_at: datetime


class ArchiveCreate(BaseModel):
    note: str | None = None


class ArchiveOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    competition_id: str
    snapshot_key: str | None
    archived_by: str | None
    note: str | None
    created_at: datetime


# ─────────────── 内部工具 ───────────────
async def _get_competition(session: AsyncSession, competition_id: str) -> Competition:
    comp = await session.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    return comp


def _project(obj: object, fields: tuple[str, ...]) -> dict[str, object]:
    return {name: getattr(obj, name) for name in fields}


async def _collect_rows(
    session: AsyncSession, competition_id: str, data_kind: str
) -> list[dict[str, object]]:
    """按数据类型抓取赛事数据，字段顺序与 FIELDS_BY_KIND 对齐。"""
    fields = FIELDS_BY_KIND[data_kind]

    if data_kind == "ENROLLMENTS":
        stmt = (
            select(Enrollment)
            .where(Enrollment.competition_id == competition_id)
            .order_by(Enrollment.created_at)
        )
        rows = (await session.execute(stmt)).scalars().all()
    elif data_kind == "TEAMS":
        stmt = (
            select(Team)
            .where(Team.competition_id == competition_id)
            .order_by(Team.created_at)
        )
        rows = (await session.execute(stmt)).scalars().all()
    elif data_kind == "SUBMISSIONS":
        stmt = (
            select(Submission)
            .join(Enrollment, Submission.enrollment_id == Enrollment.id)
            .where(Enrollment.competition_id == competition_id)
            .order_by(Submission.created_at)
        )
        rows = (await session.execute(stmt)).scalars().all()
    elif data_kind == "REVIEWS":
        stmt = (
            select(ReviewTask)
            .where(ReviewTask.competition_id == competition_id)
            .order_by(ReviewTask.created_at)
        )
        rows = (await session.execute(stmt)).scalars().all()
    elif data_kind == "RESULTS":
        stmt = (
            select(CompetitionResult)
            .where(CompetitionResult.competition_id == competition_id)
            .order_by(CompetitionResult.rank)
        )
        rows = (await session.execute(stmt)).scalars().all()
    else:  # AUDIT
        stmt = (
            select(AuditLog)
            .where(AuditLog.object_id == competition_id)
            .order_by(AuditLog.created_at)
        )
        rows = (await session.execute(stmt)).scalars().all()

    return [_project(row, fields) for row in rows]


def _render(rows: list[dict[str, object]], fields: tuple[str, ...], export_format: str) -> str:
    if export_format == "JSON":
        return json.dumps(rows, ensure_ascii=False, default=str)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(fields), extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def _summary(job: ExportJob) -> ExportSummary:
    return ExportSummary.model_validate(job)


# ─────────────── 导出 ───────────────
@router.post(
    "/competitions/{competition_id}/exports",
    response_model=ExportSummary,
    summary="生成数据导出（FR-025）",
)
async def create_export(
    competition_id: str,
    payload: ExportCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> ExportSummary:
    await _get_competition(session, competition_id)

    if payload.data_kind not in ALLOWED_DATA_KINDS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"不支持的数据类型：{payload.data_kind}")
    if payload.export_format not in ALLOWED_EXPORT_FORMATS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"不支持的导出格式：{payload.export_format}")
    if payload.export_format == "ZIP" and payload.data_kind != "ALL":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "ZIP 归档包仅支持 data_kind=ALL")
    if payload.data_kind == "ALL" and payload.export_format != "ZIP":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "data_kind=ALL 仅支持 ZIP 导出")

    if payload.data_kind == "ALL":
        comp = await _get_competition(session, competition_id)
        buffer = io.BytesIO()
        counts: dict[str, int] = {}
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for kind in ("ENROLLMENTS", "TEAMS", "SUBMISSIONS", "REVIEWS", "RESULTS", "AUDIT"):
                kind_rows = await _collect_rows(session, competition_id, kind)
                counts[kind] = len(kind_rows)
                zf.writestr(
                    f"{kind}.csv",
                    _render(kind_rows, FIELDS_BY_KIND[kind], "CSV"),
                )
            manifest = {
                "competition_id": competition_id,
                "competition_title": comp.title,
                "generated_at": datetime.now(UTC).isoformat(),
                "counts": counts,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        row_count = sum(counts.values())
        content = base64.b64encode(buffer.getvalue()).decode("ascii")
    else:
        fields = FIELDS_BY_KIND[payload.data_kind]
        rows = await _collect_rows(session, competition_id, payload.data_kind)
        row_count = len(rows)
        content = _render(rows, fields, payload.export_format)

    job = ExportJob(
        competition_id=competition_id,
        data_kind=payload.data_kind,
        export_format=payload.export_format,
        status=ExportStatus.COMPLETED.value,
        row_count=row_count,
        content=content,
        requested_by=admin.id,
    )
    session.add(job)
    await session.flush()

    await audit.record(
        session,
        action=AuditAction.EXPORT,
        object_type="ExportJob",
        object_id=job.id,
        actor=admin,
        after={
            "competition_id": competition_id,
            "data_kind": payload.data_kind,
            "export_format": payload.export_format,
            "row_count": job.row_count,
        },
    )
    return _summary(job)


@router.get(
    "/competitions/{competition_id}/exports",
    response_model=list[ExportSummary],
    summary="赛事导出任务列表（FR-025）",
)
async def list_exports(
    competition_id: str,
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[ExportSummary]:
    await _get_competition(session, competition_id)
    stmt = (
        select(ExportJob)
        .where(ExportJob.competition_id == competition_id)
        .order_by(ExportJob.created_at.desc())
    )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [_summary(job) for job in rows]


@router.get("/exports/{export_id}/content", summary="下载导出内容（FR-025）")
async def download_export(
    export_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> Response:
    job = await session.get(ExportJob, export_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "导出任务不存在")
    if job.export_format == "ZIP":
        try:
            payload = base64.b64decode(job.content.encode("ascii"))
        except Exception as exc:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "ZIP 导出内容损坏") from exc
        return Response(
            content=payload,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="competition-{job.competition_id[:8]}.zip"'
            },
        )
    media_type = (
        "text/csv; charset=utf-8" if job.export_format == "CSV" else "application/json"
    )
    return PlainTextResponse(job.content, media_type=media_type)


# ─────────────── 归档 ───────────────
@router.post(
    "/competitions/{competition_id}/archive",
    response_model=ArchiveOut,
    summary="归档赛事（FR-025）",
)
async def archive_competition(
    competition_id: str,
    payload: ArchiveCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> ArchiveOut:
    comp = await _get_competition(session, competition_id)
    current = CompetitionState(comp.state)

    is_normal = current is CompetitionState.APPEAL
    is_forced = current in FORCE_ARCHIVE_SOURCES
    if not (is_normal or is_forced):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"当前状态 {current.value} 不允许归档，请先将赛事推进到申诉阶段或符合强制归档条件",
        )

    # 强制归档属于高风险操作，必须留下可追溯的原因。
    if is_forced and (payload.note is None or len(payload.note.strip()) < 5):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "强制归档必须填写至少 5 个字的原因说明")

    before_state = current.value
    comp.state = CompetitionState.ARCHIVED.value
    snapshot = await _build_archive_snapshot(session, comp)
    record = ArchiveRecord(
        competition_id=competition_id,
        snapshot_key=f"archive/{competition_id}/{uuid4().hex}.json",
        archived_by=admin.id,
        note=payload.note,
    )
    payload_bytes = json.dumps(snapshot, ensure_ascii=False, default=str).encode("utf-8")
    await asyncio.to_thread(get_storage().put_bytes, record.snapshot_key, payload_bytes)
    session.add(record)

    await audit.record(
        session,
        action=AuditAction.ARCHIVE,
        object_type="Competition",
        object_id=competition_id,
        actor=admin,
        before={"state": before_state},
        after={"state": CompetitionState.ARCHIVED.value, "snapshot_key": record.snapshot_key},
        reason=payload.note,
    )
    await session.flush()
    return ArchiveOut.model_validate(record)


@router.get(
    "/competitions/{competition_id}/archive",
    response_model=list[ArchiveOut],
    summary="赛事归档记录（FR-025）",
)
async def list_archives(
    competition_id: str,
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _user: User = Depends(get_current_user),
) -> list[ArchiveOut]:
    stmt = (
        select(ArchiveRecord)
        .where(ArchiveRecord.competition_id == competition_id)
        .order_by(ArchiveRecord.created_at.desc())
    )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [ArchiveOut.model_validate(row) for row in rows]


@router.get(
    "/competitions/{competition_id}/archive/{archive_id}/content",
    summary="下载归档快照（FR-025）",
)
async def download_archive_snapshot(
    competition_id: str,
    archive_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> PlainTextResponse:
    record = await session.get(ArchiveRecord, archive_id)
    if record is None or record.competition_id != competition_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归档记录不存在")
    if not record.snapshot_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归档快照不存在")
    path = get_storage().path_of(record.snapshot_key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归档快照文件不存在")
    content = await asyncio.to_thread(path.read_text, encoding="utf-8")
    return PlainTextResponse(
        content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{archive_id}.json"'},
    )


def _pick(obj: object, fields: tuple[str, ...]) -> dict[str, object]:
    return {f: getattr(obj, f, None) for f in fields}


async def _build_archive_snapshot(session: AsyncSession, comp: Competition) -> dict[str, object]:
    """把赛事关联的全量业务数据序列化为可恢复快照。"""
    teams = (
        await session.execute(select(Team).where(Team.competition_id == comp.id))
    ).scalars().all()
    team_members = (
        await session.execute(
            select(TeamMember)
            .join(Team, TeamMember.team_id == Team.id)
            .where(Team.competition_id == comp.id)
        )
    ).scalars().all()
    enrollments = (
        await session.execute(select(Enrollment).where(Enrollment.competition_id == comp.id))
    ).scalars().all()
    submissions = (
        await session.execute(
            select(Submission)
            .join(Enrollment, Submission.enrollment_id == Enrollment.id)
            .where(Enrollment.competition_id == comp.id)
        )
    ).scalars().all()
    versions = (
        await session.execute(
            select(SubmissionVersion)
            .join(Submission, SubmissionVersion.submission_id == Submission.id)
            .join(Enrollment, Submission.enrollment_id == Enrollment.id)
            .where(Enrollment.competition_id == comp.id)
        )
    ).scalars().all()
    tasks = (
        await session.execute(
            select(ReviewTask).where(ReviewTask.competition_id == comp.id)
        )
    ).scalars().all()
    scores = (
        await session.execute(
            select(ScoreRecord)
            .join(ReviewTask, ScoreRecord.task_id == ReviewTask.id)
            .where(ReviewTask.competition_id == comp.id)
        )
    ).scalars().all()
    results = (
        await session.execute(
            select(CompetitionResult).where(CompetitionResult.competition_id == comp.id)
        )
    ).scalars().all()
    appeals = (
        await session.execute(select(Appeal).where(Appeal.competition_id == comp.id))
    ).scalars().all()

    related_ids = {comp.id}
    related_ids.update(t.id for t in teams)
    related_ids.update(m.id for m in team_members)
    related_ids.update(e.id for e in enrollments)
    related_ids.update(s.id for s in submissions)
    related_ids.update(v.id for v in versions)
    related_ids.update(t.id for t in tasks)
    related_ids.update(r.id for r in results)
    related_ids.update(a.id for a in appeals)
    audit_logs = (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.object_id.in_(related_ids))
            .order_by(AuditLog.created_at)
        )
    ).scalars().all()

    return {
        "schema_version": 1,
        "competition": _pick(
            comp,
            (
                "id",
                "title",
                "edition",
                "organizer",
                "description",
                "state",
                "min_team_size",
                "max_team_size",
                "require_school_review",
                "rule_profile_id",
                "registration_opens_at",
                "registration_closes_at",
                "submission_opens_at",
                "submission_closes_at",
                "review_closes_at",
                "result_publishes_at",
                "appeal_opens_at",
                "appeal_closes_at",
                "created_at",
            ),
        ),
        "teams": [
            _pick(t, ("id", "competition_id", "name", "school", "invite_code", "created_at"))
            for t in teams
        ],
        "team_members": [
            _pick(
                m,
                (
                    "id",
                    "team_id",
                    "user_id",
                    "role_in_team",
                    "contact",
                    "confirmed_at",
                    "created_at",
                ),
            )
            for m in team_members
        ],
        "enrollments": [
            _pick(
                e,
                (
                    "id",
                    "competition_id",
                    "team_id",
                    "status",
                    "review_comment",
                    "reviewed_by",
                    "reviewed_at",
                    "created_at",
                ),
            )
            for e in enrollments
        ],
        "submissions": [
            _pick(
                s,
                (
                    "id",
                    "enrollment_id",
                    "status",
                    "current_version_id",
                    "submitted_at",
                    "school_review_status",
                    "school_reviewed_version_id",
                    "school_review_comment",
                    "school_reviewed_by",
                    "school_reviewed_at",
                    "school_review_requested_at",
                    "created_at",
                ),
            )
            for s in submissions
        ],
        "submission_versions": [
            _pick(
                v,
                (
                    "id",
                    "submission_id",
                    "version_no",
                    "blob_id",
                    "note",
                    "uploaded_by",
                    "created_at",
                ),
            )
            for v in versions
        ],
        "review_tasks": [
            _pick(
                t,
                (
                    "id",
                    "competition_id",
                    "submission_id",
                    "reviewer_id",
                    "status",
                    "due_at",
                    "material_ref",
                    "created_at",
                ),
            )
            for t in tasks
        ],
        "scores": [
            _pick(
                s,
                (
                    "id",
                    "task_id",
                    "reviewer_id",
                    "dimension_json",
                    "total_score",
                    "comment",
                    "authority",
                    "is_final",
                    "created_at",
                ),
            )
            for s in scores
        ],
        "results": [
            _pick(
                r,
                (
                    "id",
                    "competition_id",
                    "team_id",
                    "team_name",
                    "final_score",
                    "rank",
                    "award",
                    "status",
                    "review_count",
                    "published_at",
                    "created_at",
                ),
            )
            for r in results
        ],
        "appeals": [
            _pick(
                a,
                (
                    "id",
                    "appeal_no",
                    "competition_id",
                    "team_id",
                    "submitted_by",
                    "reason",
                    "status",
                    "resolution",
                    "decision",
                    "handled_by",
                    "handled_at",
                    "created_at",
                ),
            )
            for a in appeals
        ],
        "audit_logs": [
            _pick(
                log,
                (
                    "id",
                    "actor_id",
                    "actor_email",
                    "action",
                    "object_type",
                    "object_id",
                    "before_json",
                    "after_json",
                    "reason",
                    "created_at",
                ),
            )
            for log in audit_logs
        ],
    }


@router.post(
    "/competitions/{competition_id}/archive/{archive_id}/restore",
    summary="从归档快照恢复为新的草稿赛事副本（FR-025）",
)
async def restore_archive_snapshot(
    competition_id: str,
    archive_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> dict[str, object]:
    record = await session.get(ArchiveRecord, archive_id)
    if record is None or record.competition_id != competition_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归档记录不存在")
    if not record.snapshot_key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归档快照不存在")
    path = get_storage().path_of(record.snapshot_key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归档快照文件不存在")
    raw = await asyncio.to_thread(path.read_text, encoding="utf-8")
    try:
        snapshot = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "归档快照格式损坏") from exc
    comp_data = snapshot.get("competition")
    if not isinstance(comp_data, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "归档快照缺少赛事信息")

    rule_profile_id = comp_data.get("rule_profile_id")
    if rule_profile_id:
        from app.models import RuleProfile

        if await session.get(RuleProfile, str(rule_profile_id)) is None:
            rule_profile_id = None

    new_comp = Competition(
        id=str(uuid4()),
        title=f"{comp_data.get('title', '未命名赛事')}（恢复副本）",
        edition=comp_data.get("edition"),
        organizer=comp_data.get("organizer"),
        description=comp_data.get("description"),
        state=CompetitionState.DRAFT.value,
        min_team_size=int(comp_data.get("min_team_size") or 1),
        max_team_size=int(comp_data.get("max_team_size") or 3),
        require_school_review=bool(comp_data.get("require_school_review") or False),
        rule_profile_id=rule_profile_id,
        created_by=admin.id,
    )
    session.add(new_comp)

    team_map: dict[str, str] = {}
    for item in snapshot.get("teams", []):
        new_id = str(uuid4())
        team_map[str(item.get("id"))] = new_id
        session.add(
            Team(
                id=new_id,
                competition_id=new_comp.id,
                name=item.get("name") or "恢复队伍",
                school=item.get("school"),
                invite_code=(str(uuid4())[:8]),
            )
        )
    await session.flush()

    for item in snapshot.get("team_members", []):
        uid = item.get("user_id")
        if not uid or await session.get(User, str(uid)) is None:
            continue
        mapped_team = team_map.get(str(item.get("team_id")))
        if mapped_team is None:
            continue
        session.add(
            TeamMember(
                id=str(uuid4()),
                team_id=mapped_team,
                user_id=str(uid),
                role_in_team=item.get("role_in_team") or "MEMBER",
                contact=item.get("contact"),
                confirmed_at=(
                    datetime.fromisoformat(item["confirmed_at"])
                    if isinstance(item.get("confirmed_at"), str)
                    else None
                ),
            )
        )

    enrollment_map: dict[str, str] = {}
    for item in snapshot.get("enrollments", []):
        mapped_team = team_map.get(str(item.get("team_id")))
        if mapped_team is None:
            continue
        new_id = str(uuid4())
        enrollment_map[str(item.get("id"))] = new_id
        session.add(
            Enrollment(
                id=new_id,
                competition_id=new_comp.id,
                team_id=mapped_team,
                status=item.get("status") or "PENDING",
                review_comment=item.get("review_comment"),
            )
        )
    await session.flush()

    submission_map: dict[str, str] = {}
    for item in snapshot.get("submissions", []):
        mapped_enr = enrollment_map.get(str(item.get("enrollment_id")))
        if mapped_enr is None:
            continue
        new_id = str(uuid4())
        submission_map[str(item.get("id"))] = new_id
        session.add(
            Submission(
                id=new_id,
                enrollment_id=mapped_enr,
                status=item.get("status") or "DRAFT",
                submitted_at=(
                    datetime.fromisoformat(item["submitted_at"])
                    if isinstance(item.get("submitted_at"), str)
                    else None
                ),
                school_review_status=item.get("school_review_status") or "NOT_SUBMITTED",
                school_review_comment=item.get("school_review_comment"),
            )
        )
    await session.flush()

    version_map: dict[str, str] = {}
    for item in snapshot.get("submission_versions", []):
        mapped_sub = submission_map.get(str(item.get("submission_id")))
        blob_id = item.get("blob_id")
        if mapped_sub is None or not blob_id or await session.get(BlobObject, str(blob_id)) is None:
            continue
        new_id = str(uuid4())
        version_map[str(item.get("id"))] = new_id
        session.add(
            SubmissionVersion(
                id=new_id,
                submission_id=mapped_sub,
                version_no=int(item.get("version_no") or 1),
                blob_id=str(blob_id),
                note=item.get("note"),
                parse_status="NOT_PARSED",
            )
        )
    await session.flush()

    for item in snapshot.get("submissions", []):
        mapped_sub = submission_map.get(str(item.get("id")))
        old_cur = item.get("current_version_id")
        if mapped_sub is not None and old_cur and str(old_cur) in version_map:
            sub = await session.get(Submission, mapped_sub)
            if sub is not None:
                sub.current_version_id = version_map[str(old_cur)]

    task_map: dict[str, str] = {}
    for item in snapshot.get("review_tasks", []):
        mapped_sub = submission_map.get(str(item.get("submission_id")))
        reviewer_id = item.get("reviewer_id")
        if (
            mapped_sub is None
            or not reviewer_id
            or await session.get(User, str(reviewer_id)) is None
        ):
            continue
        new_id = str(uuid4())
        task_map[str(item.get("id"))] = new_id
        session.add(
            ReviewTask(
                id=new_id,
                competition_id=new_comp.id,
                submission_id=mapped_sub,
                reviewer_id=str(reviewer_id),
                status=item.get("status") or "ASSIGNED",
                material_ref=item.get("material_ref") or uuid4().hex[:12].upper(),
            )
        )
    await session.flush()

    for item in snapshot.get("scores", []):
        mapped_task = task_map.get(str(item.get("task_id")))
        reviewer_id = item.get("reviewer_id")
        if mapped_task is None or not reviewer_id or await session.get(User, str(reviewer_id)) is None:
            continue
        session.add(
            ScoreRecord(
                id=str(uuid4()),
                task_id=mapped_task,
                reviewer_id=str(reviewer_id),
                dimension_json=item.get("dimension_json") or "{}",
                total_score=float(item.get("total_score") or 0.0),
                comment=item.get("comment"),
                authority=item.get("authority") or "HUMAN",
                is_final=bool(item.get("is_final", True)),
            )
        )

    for item in snapshot.get("results", []):
        mapped_team = team_map.get(str(item.get("team_id")))
        if mapped_team is None:
            continue
        session.add(
            CompetitionResult(
                id=str(uuid4()),
                competition_id=new_comp.id,
                team_id=mapped_team,
                team_name=item.get("team_name") or "",
                final_score=float(item.get("final_score") or 0.0),
                rank=item.get("rank"),
                award=item.get("award"),
                status="DRAFT",
                review_count=int(item.get("review_count") or 0),
            )
        )

    for item in snapshot.get("appeals", []):
        mapped_team = team_map.get(str(item.get("team_id")))
        if mapped_team is None:
            continue
        session.add(
            Appeal(
                id=str(uuid4()),
                appeal_no=f"AP-{uuid4().hex[:8].upper()}",
                competition_id=new_comp.id,
                team_id=mapped_team,
                submitted_by=None,
                reason=item.get("reason") or "",
                status=item.get("status") or "OPEN",
                resolution=item.get("resolution"),
                decision=item.get("decision"),
            )
        )

    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="Competition",
        object_id=new_comp.id,
        actor=admin,
        after={
            "restored_from_archive": record.id,
            "source_competition_id": competition_id,
            "teams": len(team_map),
            "enrollments": len(enrollment_map),
            "submissions": len(submission_map),
        },
        reason="从归档快照恢复赛事副本",
    )
    return {
        "competition_id": new_comp.id,
        "title": new_comp.title,
        "source_archive_id": record.id,
        "restored": {
            "teams": len(team_map),
            "enrollments": len(enrollment_map),
            "submissions": len(submission_map),
            "versions": len(version_map),
            "review_tasks": len(task_map),
        },
    }
