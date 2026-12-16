"""队伍邀请/导师确认、全量 ZIP 导出/归档恢复、统计时间范围与分布测试。"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.models import CompetitionResult, Enrollment, Team, TeamMember
from tests.test_flow import _create_competition, _transition


async def test_invite_code_join_and_duplicate_and_capacity(client, admin_headers, captain_headers):
    comp_id = await _create_competition(client, admin_headers, title="邀请码测试赛", max_team_size=2)
    await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
    team = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "邀请码队"},
        headers=captain_headers,
    )
    assert team.status_code == 201, team.text
    invite_code = team.json()["invite_code"]

    member_login = await client.post(
        "/api/auth/login", json={"email": "member@test.edu", "password": "Passw0rd!"}
    )
    member_headers = {"Authorization": f"Bearer {member_login.json()['access_token']}"}

    invalid = await client.post(
        "/api/teams/join", json={"invite_code": "NOPE0000"}, headers=member_headers
    )
    assert invalid.status_code == 404

    joined = await client.post(
        "/api/teams/join", json={"invite_code": invite_code.lower()}, headers=member_headers
    )
    assert joined.status_code == 200, joined.text
    emails = {m["email"] for m in joined.json()["members"]}
    assert "member@test.edu" in emails

    duplicate = await client.post(
        "/api/teams/join", json={"invite_code": invite_code}, headers=member_headers
    )
    assert duplicate.status_code == 409

    # 队伍人数上限：1 人队伍拒绝新成员
    comp2 = await _create_competition(
        client, admin_headers, title="容量测试赛", min_team_size=1, max_team_size=1
    )
    await _transition(client, admin_headers, comp2, "REGISTRATION_OPEN")
    team2 = await client.post(
        "/api/teams",
        json={"competition_id": comp2, "name": "单人队"},
        headers=captain_headers,
    )
    full = await client.post(
        "/api/teams/join",
        json={"invite_code": team2.json()["invite_code"]},
        headers=member_headers,
    )
    assert full.status_code == 409


async def test_advisor_binding_requires_confirmation(client, admin_headers, captain_headers):
    comp_id = await _create_competition(client, admin_headers, title="导师确认赛")
    await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
    team = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "导师确认队"},
        headers=captain_headers,
    )
    team_id = team.json()["id"]

    created_teacher = await client.post(
        "/api/users",
        json={
            "email": "advisor-x@test.edu",
            "name": "指导教师甲",
            "password": "StrongPass1!",
            "role": "TEACHER",
            "school": "浙江树人学院",
        },
        headers=admin_headers,
    )
    assert created_teacher.status_code == 201, created_teacher.text
    teacher_login = await client.post(
        "/api/auth/login",
        json={"email": "advisor-x@test.edu", "password": "StrongPass1!"},
    )
    teacher_headers = {"Authorization": f"Bearer {teacher_login.json()['access_token']}"}

    added = await client.post(
        f"/api/teams/{team_id}/members",
        json={"email": "advisor-x@test.edu", "role_in_team": "ADVISOR"},
        headers=captain_headers,
    )
    assert added.status_code == 200, added.text
    advisor_row = [m for m in added.json()["members"] if m["email"] == "advisor-x@test.edu"][0]
    assert advisor_row["confirmed_at"] is None

    wrong_user = await client.post(
        f"/api/teams/{team_id}/confirm-advisor", headers=captain_headers
    )
    assert wrong_user.status_code == 403

    confirmed = await client.post(
        f"/api/teams/{team_id}/confirm-advisor", headers=teacher_headers
    )
    assert confirmed.status_code == 200, confirmed.text
    advisor_after = [
        m for m in confirmed.json()["members"] if m["email"] == "advisor-x@test.edu"
    ][0]
    assert advisor_after["confirmed_at"] is not None

    cap_notes = await client.get("/api/notifications/mine", headers=captain_headers)
    assert any("指导教师已确认绑定" in n["title"] for n in cap_notes.json())


async def test_export_zip_bundle_and_archive_restore(client, admin_headers, captain_headers):
    comp_id = await _create_competition(client, admin_headers, title="归档恢复测试赛")
    await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
    team = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "恢复测试队", "school": "浙江树人学院"},
        headers=captain_headers,
    )
    assert team.status_code == 201
    enr = await client.post(
        "/api/enrollments",
        json={"competition_id": comp_id, "team_id": team.json()["id"]},
        headers=captain_headers,
    )
    assert enr.status_code == 201

    bad_combo = await client.post(
        f"/api/competitions/{comp_id}/exports",
        json={"data_kind": "ALL", "export_format": "JSON"},
        headers=admin_headers,
    )
    assert bad_combo.status_code == 400
    bad_combo2 = await client.post(
        f"/api/competitions/{comp_id}/exports",
        json={"data_kind": "RESULTS", "export_format": "ZIP"},
        headers=admin_headers,
    )
    assert bad_combo2.status_code == 400

    zip_job = await client.post(
        f"/api/competitions/{comp_id}/exports",
        json={"data_kind": "ALL", "export_format": "ZIP"},
        headers=admin_headers,
    )
    assert zip_job.status_code == 200, zip_job.text
    job = zip_job.json()
    assert job["export_format"] == "ZIP"
    assert job["row_count"] >= 2

    content = await client.get(f"/api/exports/{job['id']}/content", headers=admin_headers)
    assert content.status_code == 200
    assert content.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(content.content)) as zf:
        names = set(zf.namelist())
        assert {
            "manifest.json",
            "ENROLLMENTS.csv",
            "TEAMS.csv",
            "SUBMISSIONS.csv",
            "REVIEWS.csv",
            "RESULTS.csv",
            "AUDIT.csv",
        } <= names
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["competition_id"] == comp_id
        assert manifest["counts"]["TEAMS"] == 1

    archived = await client.post(
        f"/api/competitions/{comp_id}/archive",
        json={"note": "归档恢复测试流程"},
        headers=admin_headers,
    )
    assert archived.status_code == 200, archived.text
    archive_id = archived.json()["id"]

    denied = await client.post(
        f"/api/competitions/{comp_id}/archive/{archive_id}/restore",
        headers=captain_headers,
    )
    assert denied.status_code == 403

    restored = await client.post(
        f"/api/competitions/{comp_id}/archive/{archive_id}/restore",
        headers=admin_headers,
    )
    assert restored.status_code == 200, restored.text
    body = restored.json()
    new_id = body["competition_id"]
    assert new_id != comp_id
    assert "恢复副本" in body["title"]
    assert body["restored"]["teams"] == 1
    assert body["restored"]["enrollments"] == 1

    new_comp = await client.get(f"/api/competitions/{new_id}", headers=admin_headers)
    assert new_comp.status_code == 200
    assert new_comp.json()["state"] == "DRAFT"

    async with SessionLocal() as session:
        team_count = (
            await session.execute(
                select(func.count(Team.id)).where(Team.competition_id == new_id)
            )
        ).scalar_one()
        enr_count = (
            await session.execute(
                select(func.count(Enrollment.id)).where(Enrollment.competition_id == new_id)
            )
        ).scalar_one()
        member_count = (
            await session.execute(
                select(func.count(TeamMember.id))
                .join(Team, TeamMember.team_id == Team.id)
                .where(Team.competition_id == new_id)
            )
        ).scalar_one()
    assert team_count == 1
    assert enr_count == 1
    assert member_count >= 1


async def test_statistics_time_range_and_distributions(client, admin_headers):
    comp_id = await _create_competition(client, admin_headers, title="统计增强测试赛")
    async with SessionLocal() as session:
        t1 = Team(competition_id=comp_id, name="甲队", school="A大学")
        t2 = Team(competition_id=comp_id, name="乙队", school="B大学")
        session.add_all([t1, t2])
        await session.flush()
        session.add_all(
            [
                Enrollment(competition_id=comp_id, team_id=t1.id, status="APPROVED"),
                Enrollment(competition_id=comp_id, team_id=t2.id, status="PENDING"),
                CompetitionResult(
                    competition_id=comp_id,
                    team_id=t1.id,
                    team_name="甲队",
                    final_score=95.0,
                    rank=1,
                    award="一等奖",
                    status="PUBLISHED",
                ),
                CompetitionResult(
                    competition_id=comp_id,
                    team_id=t2.id,
                    team_name="乙队",
                    final_score=75.0,
                    rank=2,
                    award="二等奖",
                    status="PUBLISHED",
                ),
            ]
        )
        await session.commit()

    full = await client.get(
        f"/api/competitions/{comp_id}/statistics", headers=admin_headers
    )
    assert full.status_code == 200, full.text
    stats = full.json()
    assert stats["result"]["score_distribution"]["90-100"] == 1
    assert stats["result"]["score_distribution"]["70-79"] == 1
    assert stats["team"]["by_school"] == {"A大学": 1, "B大学": 1}
    assert stats["enrollment"]["total"] == 2
    assert stats["start_at"] is None and stats["end_at"] is None

    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    empty = await client.get(
        f"/api/competitions/{comp_id}/statistics",
        params={"start_at": future},
        headers=admin_headers,
    )
    assert empty.status_code == 200, empty.text
    empty_stats = empty.json()
    assert empty_stats["enrollment"]["total"] == 0
    assert empty_stats["team"]["total"] == 0
    assert empty_stats["result"]["total"] == 0
    assert empty_stats["start_at"] is not None

    bad_range = await client.get(
        f"/api/competitions/{comp_id}/statistics",
        params={"start_at": future, "end_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()},
        headers=admin_headers,
    )
    assert bad_range.status_code == 400
