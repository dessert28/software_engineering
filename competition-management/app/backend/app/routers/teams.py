"""路由：队伍与报名（FR-006～FR-008）。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.constants import (
    AuditAction,
    CompetitionState,
    EnrollmentStatus,
    Role,
    TeamMemberRole,
)
from app.core.deps import get_current_user, require_roles
from app.core.security import hash_password
from app.db.session import get_session
from app.models import Competition, Enrollment, Team, TeamMember, User
from app.schemas import (
    EnrollmentCreate,
    EnrollmentOut,
    EnrollmentReview,
    TeamCreate,
    TeamMemberAdd,
    TeamOut,
)
from app.services import audit, paper_library
from app.services.notify import notify_users
from app.services.rules import ensure_not_paused

router = APIRouter(tags=["队伍与报名"])

_admin = require_roles(Role.ADMIN)


async def _load_team(session: AsyncSession, team_id: str) -> Team:
    stmt = (
        select(Team)
        .where(Team.id == team_id)
        .options(selectinload(Team.members).selectinload(TeamMember.user))
        .execution_options(populate_existing=True)
    )
    team = (await session.execute(stmt)).scalar_one_or_none()
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "队伍不存在")
    return team


# ───────────────────── 队伍 ─────────────────────
@router.post("/teams", response_model=TeamOut, status_code=201, summary="创建队伍（FR-006）")
async def create_team(
    payload: TeamCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TeamOut:
    # FR-006：学生账号（CAPTAIN/MEMBER）均可建队，并在当前队伍中成为队长；
    # 账号角色不固定赛事内的队长/队员身份，跨赛事可按不同队伍角色参与。
    if user.role not in (Role.CAPTAIN.value, Role.MEMBER.value):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有学生账号可以创建队伍")
    comp = await session.get(Competition, payload.competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    ensure_not_paused(comp)
    # 报名开放期可建队；论文库 5 类评级赛事长期开放报名，提交开放期同样可建队
    is_event = await paper_library.is_event_competition(session, comp.id)
    if comp.state != CompetitionState.REGISTRATION_OPEN.value and not (
        is_event and comp.state == CompetitionState.SUBMISSION_OPEN.value
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前不在报名开放期")

    data = payload.model_dump()
    if not (data.get("school") or "").strip():
        # 未填写所属学校时沿用建队学生账号的学校，避免队伍无学校导致同校教师校审队列/通知匹配不到
        data["school"] = user.school
    team = Team(**data)
    session.add(team)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "该赛事下已有同名队伍") from None

    # 创建者自动成为队长
    session.add(
        TeamMember(team_id=team.id, user_id=user.id, role_in_team=TeamMemberRole.CAPTAIN.value)
    )
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="Team",
        object_id=team.id,
        actor=user,
        after={"name": team.name, "competition_id": team.competition_id},
    )
    await session.flush()
    return TeamOut.model_validate(await _load_team(session, team.id))


@router.get("/teams/{team_id}", response_model=TeamOut, summary="队伍详情")
async def get_team(
    team_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TeamOut:
    team = await _load_team(session, team_id)
    if user.role != Role.ADMIN.value and not any(m.user_id == user.id for m in team.members):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权查看其他队伍详情")
    return TeamOut.model_validate(team)


@router.get("/teams", response_model=list[TeamOut], summary="我所在的队伍")
async def list_my_teams(
    q: str | None = Query(default=None, max_length=100),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[TeamOut]:
    stmt = (
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(TeamMember.user_id == user.id)
        .options(selectinload(Team.members).selectinload(TeamMember.user))
    )
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Team.name.like(like) | Team.school.like(like))
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().unique().all()
    return [TeamOut.model_validate(t) for t in rows]


class JoinTeamBody(BaseModel):
    invite_code: str = Field(min_length=4, max_length=16)


@router.post("/teams/join", response_model=TeamOut, summary="凭邀请码加入队伍（FR-006）")
async def join_team(
    payload: JoinTeamBody,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TeamOut:
    if user.role not in (Role.CAPTAIN.value, Role.MEMBER.value):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "仅学生账号可凭邀请码加入队伍")
    code = payload.invite_code.strip().upper()
    team = (
        await session.execute(
            select(Team)
            .where(func.upper(Team.invite_code) == code)
            .options(selectinload(Team.members).selectinload(TeamMember.user))
        )
    ).scalars().first()
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "邀请码无效")
    comp = await session.get(Competition, team.competition_id)
    assert comp is not None
    ensure_not_paused(comp)
    is_event = await paper_library.is_event_competition(session, comp.id)
    if comp.state != CompetitionState.REGISTRATION_OPEN.value and not (
        is_event and comp.state == CompetitionState.SUBMISSION_OPEN.value
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前不在报名开放期，无法通过邀请码加入队伍")
    if any(m.user_id == user.id for m in team.members):
        raise HTTPException(status.HTTP_409_CONFLICT, "该用户已在队伍中")
    member_count = sum(1 for m in team.members if m.role_in_team != TeamMemberRole.ADVISOR.value)
    if member_count >= comp.max_team_size:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"队伍人数已达上限 {comp.max_team_size} 人"
        )
    session.add(
        TeamMember(
            team_id=team.id,
            user_id=user.id,
            role_in_team=TeamMemberRole.MEMBER.value,
            confirmed_at=datetime.now(UTC),
        )
    )
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="TeamMember",
        object_id=user.id,
        actor=user,
        after={"team_id": team.id, "role_in_team": TeamMemberRole.MEMBER.value, "via": "invite_code"},
    )
    captain_ids = [
        m.user_id for m in team.members if m.role_in_team == TeamMemberRole.CAPTAIN.value
    ]
    await notify_users(
        session,
        recipient_ids=captain_ids,
        competition_id=comp.id,
        title=f"新成员加入队伍：{team.name}",
        body=f"{user.name}（{user.email}）已通过邀请码加入队伍。",
    )
    await session.flush()
    return TeamOut.model_validate(await _load_team(session, team.id))


@router.post(
    "/teams/{team_id}/confirm-advisor",
    response_model=TeamOut,
    summary="指导教师确认绑定（FR-007）",
)
async def confirm_advisor(
    team_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TeamOut:
    team = await _load_team(session, team_id)
    membership = next(
        (
            m
            for m in team.members
            if m.user_id == user.id and m.role_in_team == TeamMemberRole.ADVISOR.value
        ),
        None,
    )
    if membership is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有被邀请的指导教师可以确认绑定")
    if membership.confirmed_at is None:
        membership.confirmed_at = datetime.now(UTC)
        await audit.record(
            session,
            action=AuditAction.UPDATE,
            object_type="TeamMember",
            object_id=membership.id,
            actor=user,
            after={"team_id": team.id, "confirmed": True},
            reason="指导教师确认绑定队伍",
        )
        captain_ids = [
            m.user_id for m in team.members if m.role_in_team == TeamMemberRole.CAPTAIN.value
        ]
        await notify_users(
            session,
            recipient_ids=captain_ids,
            competition_id=team.competition_id,
            title=f"指导教师已确认绑定：{team.name}",
            body=f"{user.name} 老师已确认担任队伍「{team.name}」的指导教师。",
        )
        await session.flush()
    return TeamOut.model_validate(await _load_team(session, team_id))


@router.post("/teams/{team_id}/members", response_model=TeamOut, summary="添加成员（FR-007）")
async def add_member(
    team_id: str,
    payload: TeamMemberAdd,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TeamOut:
    team = await _load_team(session, team_id)
    comp = await session.get(Competition, team.competition_id)
    assert comp is not None

    # 只有队长和管理员能加人
    is_captain = any(m.user_id == user.id and m.role_in_team == TeamMemberRole.CAPTAIN.value for m in team.members)
    if not is_captain and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有队长或管理员可以添加成员")

    if payload.role_in_team != TeamMemberRole.ADVISOR:
        current = sum(1 for m in team.members if m.role_in_team != TeamMemberRole.ADVISOR.value)
        if current >= comp.max_team_size:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"队伍人数已达上限 {comp.max_team_size} 人"
            )

    # 按 user_id 或 email 定位用户；两者都没有则新建一个 MEMBER 账号
    target: User | None = None
    if payload.user_id:
        target = await session.get(User, payload.user_id)
    elif payload.email:
        target = (
            await session.execute(select(User).where(User.email == payload.email))
        ).scalar_one_or_none()
        if target is None:
            if not payload.name:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "新建成员时必须提供 name")
            target = User(
                email=payload.email,
                name=payload.name,
                role=Role.MEMBER.value,
                password_hash=hash_password("Passw0rd!"),
            )
            session.add(target)
            await session.flush()
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "必须提供 user_id 或 email")

    dup = (
        await session.execute(
            select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == target.id)
        )
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "该用户已在队伍中")

    session.add(
        TeamMember(
            team_id=team_id,
            user_id=target.id,
            role_in_team=payload.role_in_team.value,
            contact=payload.contact,
            confirmed_at=(
                None
                if payload.role_in_team == TeamMemberRole.ADVISOR
                else datetime.now(UTC)
            ),
        )
    )
    await session.flush()
    return TeamOut.model_validate(await _load_team(session, team_id))


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    school: str | None = Field(default=None, max_length=200)


class TransferCaptainBody(BaseModel):
    user_id: str


@router.patch("/teams/{team_id}", response_model=TeamOut, summary="修改队伍信息（FR-007）")
async def update_team(
    team_id: str,
    payload: TeamUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TeamOut:
    team = await _load_team(session, team_id)
    is_captain = any(
        m.user_id == user.id and m.role_in_team == TeamMemberRole.CAPTAIN.value
        for m in team.members
    )
    if not is_captain and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有队长或管理员可以修改队伍信息")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return TeamOut.model_validate(team)
    before = {k: getattr(team, k) for k in changes}
    for k, v in changes.items():
        if isinstance(v, str):
            v = v.strip() or (None if k == "school" else v)
        setattr(team, k, v)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "该赛事下已有同名队伍") from None
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Team",
        object_id=team.id,
        actor=user,
        before=before,
        after=changes,
    )
    return TeamOut.model_validate(await _load_team(session, team_id))


@router.delete(
    "/teams/{team_id}/members/{user_id}",
    status_code=204,
    summary="移除队伍成员（FR-007）",
)
async def remove_team_member(
    team_id: str,
    user_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> None:
    team = await _load_team(session, team_id)
    is_captain = any(
        m.user_id == user.id and m.role_in_team == TeamMemberRole.CAPTAIN.value
        for m in team.members
    )
    if not is_captain and user.role != Role.ADMIN.value and user.id != user_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有队长、管理员或本人可以移除成员")
    target = next((m for m in team.members if m.user_id == user_id), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "该成员不在队伍中")
    if target.role_in_team == TeamMemberRole.CAPTAIN.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "队长不能被移除，请先转让队长")
    await audit.record(
        session,
        action=AuditAction.DELETE,
        object_type="TeamMember",
        object_id=target.id,
        actor=user,
        before={"team_id": team_id, "user_id": user_id, "role_in_team": target.role_in_team},
    )
    await session.delete(target)
    await session.flush()


@router.post(
    "/teams/{team_id}/transfer-captain",
    response_model=TeamOut,
    summary="转让队长（FR-007）",
)
async def transfer_captain(
    team_id: str,
    payload: TransferCaptainBody,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> TeamOut:
    team = await _load_team(session, team_id)
    is_captain = any(
        m.user_id == user.id and m.role_in_team == TeamMemberRole.CAPTAIN.value
        for m in team.members
    )
    if not is_captain and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有队长或管理员可以转让队长")
    if not any(m.user_id == payload.user_id for m in team.members):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "目标用户不在队伍中")
    target = next(m for m in team.members if m.user_id == payload.user_id)
    if target.role_in_team == TeamMemberRole.ADVISOR.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "指导教师不能担任队长")
    before = {
        m.user_id: m.role_in_team for m in team.members
    }
    for m in team.members:
        if m.role_in_team == TeamMemberRole.CAPTAIN.value:
            m.role_in_team = TeamMemberRole.MEMBER.value
        elif m.user_id == payload.user_id:
            m.role_in_team = TeamMemberRole.CAPTAIN.value
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Team",
        object_id=team.id,
        actor=user,
        before={"roles": before},
        after={"captain_user_id": payload.user_id},
    )
    await session.flush()
    return TeamOut.model_validate(await _load_team(session, team_id))


@router.post(
    "/enrollments/{enrollment_id}/resubmit",
    response_model=EnrollmentOut,
    summary="补充材料后重新提交报名（FR-008）",
)
async def resubmit_enrollment(
    enrollment_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> EnrollmentOut:
    enr = (
        await session.execute(
            select(Enrollment)
            .where(Enrollment.id == enrollment_id)
            .options(selectinload(Enrollment.team))
        )
    ).scalar_one_or_none()
    if enr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "报名记录不存在")
    team = await _load_team(session, enr.team_id)
    is_captain = any(
        m.user_id == user.id and m.role_in_team == TeamMemberRole.CAPTAIN.value
        for m in team.members
    )
    if not is_captain and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有队长或管理员可以重新提交报名")
    if enr.status != EnrollmentStatus.NEEDS_INFO.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有需补充材料的报名可以重新提交")
    comp = await session.get(Competition, enr.competition_id)
    if comp is not None and comp.state not in (
        CompetitionState.REGISTRATION_OPEN.value,
        CompetitionState.REGISTRATION_CLOSED.value,
        CompetitionState.QUALIFICATION_REVIEW.value,
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前赛事阶段不再受理报名补正")

    before = {"status": enr.status}
    enr.status = EnrollmentStatus.PENDING.value
    enr.reviewed_by = None
    enr.reviewed_at = None
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Enrollment",
        object_id=enr.id,
        actor=user,
        before=before,
        after={"status": enr.status},
        reason="补充材料后重新提交",
    )
    admin_ids = (
        await session.execute(
            select(User.id).where(User.role == Role.ADMIN.value, User.is_active.is_(True))
        )
    ).scalars().all()
    await notify_users(
        session,
        recipient_ids=admin_ids,
        competition_id=enr.competition_id,
        title=f"报名补正待复审：{team.name}",
        body=f"队伍「{team.name}」已完成材料补充并重新提交报名，请复审。",
    )
    await session.flush()
    return EnrollmentOut.model_validate(enr)


# ───────────────────── 报名 ─────────────────────
@router.post("/enrollments", response_model=EnrollmentOut, status_code=201, summary="提交报名")
async def create_enrollment(
    payload: EnrollmentCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> EnrollmentOut:
    comp = await session.get(Competition, payload.competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    ensure_not_paused(comp)
    is_event = await paper_library.is_event_competition(session, comp.id)
    if comp.state != CompetitionState.REGISTRATION_OPEN.value and not (
        is_event and comp.state == CompetitionState.SUBMISSION_OPEN.value
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前不在报名开放期")

    team = await _load_team(session, payload.team_id)
    is_captain = any(
        m.user_id == user.id and m.role_in_team == TeamMemberRole.CAPTAIN.value
        for m in team.members
    )
    if not is_captain and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有队长或管理员可以提交报名")
    if team.competition_id != payload.competition_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "队伍不属于该赛事")

    member_count = sum(1 for m in team.members if m.role_in_team != TeamMemberRole.ADVISOR.value)
    if member_count < comp.min_team_size:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"队伍人数不足，至少需要 {comp.min_team_size} 人"
        )

    enr = Enrollment(
        competition_id=payload.competition_id,
        team_id=payload.team_id,
        status=(
            EnrollmentStatus.APPROVED.value if is_event else EnrollmentStatus.PENDING.value
        ),
        review_comment="论文库评级赛事自动通过报名" if is_event else None,
        reviewed_at=datetime.now(UTC) if is_event else None,
    )
    session.add(enr)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "该队伍已报名此赛事") from None

    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="Enrollment",
        object_id=enr.id,
        actor=user,
        after={"team_id": team.id, "competition_id": payload.competition_id},
    )
    return EnrollmentOut.model_validate(enr)


@router.get("/enrollments", response_model=list[EnrollmentOut], summary="报名列表")
async def list_enrollments(
    competition_id: str | None = None,
    enrollment_status: EnrollmentStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[EnrollmentOut]:
    stmt = (
        select(Enrollment)
        .join(Team, Team.id == Enrollment.team_id)
        .options(selectinload(Enrollment.team))
        .order_by(Enrollment.created_at.desc())
    )
    if competition_id:
        stmt = stmt.where(Enrollment.competition_id == competition_id)
    if enrollment_status is not None:
        stmt = stmt.where(Enrollment.status == enrollment_status.value)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Team.name.like(like) | Team.school.like(like))

    if user.role != Role.ADMIN.value:
        # 非管理员只看自己队伍
        stmt = stmt.join(TeamMember, TeamMember.team_id == Enrollment.team_id).where(
            TeamMember.user_id == user.id
        )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)

    rows = (await session.execute(stmt)).scalars().unique().all()
    return [EnrollmentOut.model_validate(e) for e in rows]


@router.post(
    "/enrollments/{enrollment_id}/review",
    response_model=EnrollmentOut,
    summary="审核报名资格（FR-008）",
)
async def review_enrollment(
    enrollment_id: str,
    payload: EnrollmentReview,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> EnrollmentOut:
    enr = (
        await session.execute(
            select(Enrollment)
            .where(Enrollment.id == enrollment_id)
            .options(selectinload(Enrollment.team))
        )
    ).scalar_one_or_none()
    if enr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "报名记录不存在")

    before = {"status": enr.status}
    enr.status = payload.status.value
    enr.review_comment = payload.comment
    enr.reviewed_by = admin.id
    enr.reviewed_at = func.now()

    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Enrollment",
        object_id=enr.id,
        actor=admin,
        before=before,
        after={"status": enr.status, "comment": payload.comment},
    )
    comp = await session.get(Competition, enr.competition_id)
    member_ids = (
        await session.execute(
            select(TeamMember.user_id).where(TeamMember.team_id == enr.team_id)
        )
    ).scalars().all()
    status_label = {
        EnrollmentStatus.APPROVED.value: "已通过",
        EnrollmentStatus.REJECTED.value: "未通过",
        EnrollmentStatus.NEEDS_INFO.value: "需补充材料",
    }.get(enr.status, enr.status)
    body = f"赛事：{comp.title if comp else enr.competition_id}\n队伍：{enr.team_name or enr.team_id}\n审核状态：{status_label}"
    if payload.comment:
        body += f"\n审核意见：{payload.comment}"
    await notify_users(
        session,
        recipient_ids=member_ids,
        competition_id=enr.competition_id,
        title=f"报名审核结果：{status_label}",
        body=body,
    )
    await session.flush()
    return EnrollmentOut.model_validate(enr)
