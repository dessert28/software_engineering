"""功能补全回归：账号管理、规则档案、复核进入汇总、归档快照、申诉附件与窗口、特批提交、队伍维护。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.constants import CompetitionState
from app.db.session import SessionLocal
from app.models import Competition, Notification
from tests.conftest import login
from tests.test_flow import _create_competition, _transition, prepare_reviewable


async def _team_id(client, comp_id: str, headers: dict[str, str], name: str = "补全测试队") -> str:
    resp = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": name, "school": "浙江树人学院"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


class TestUserManagement:
    async def test_admin_creates_teacher_and_can_disable(self, client, admin_headers):
        created = await client.post(
            "/api/users",
            json={
                "email": "new-teacher@test.edu",
                "name": "新教师",
                "password": "StrongPass1!",
                "role": "TEACHER",
                "school": "浙江树人学院",
            },
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        user_id = created.json()["id"]
        assert created.json()["role"] == "TEACHER"

        login_resp = await client.post(
            "/api/auth/login",
            json={"email": "new-teacher@test.edu", "password": "StrongPass1!"},
        )
        assert login_resp.status_code == 200

        patched = await client.patch(
            f"/api/users/{user_id}", json={"is_active": False}, headers=admin_headers
        )
        assert patched.status_code == 200
        assert patched.json()["is_active"] is False

        denied = await client.post(
            "/api/auth/login",
            json={"email": "new-teacher@test.edu", "password": "StrongPass1!"},
        )
        assert denied.status_code == 403

    async def test_non_admin_cannot_create_user(self, client, captain_headers):
        resp = await client.post(
            "/api/users",
            json={
                "email": "hacker@test.edu",
                "name": "越权者",
                "password": "StrongPass1!",
                "role": "ADMIN",
            },
            headers=captain_headers,
        )
        assert resp.status_code == 403

    async def test_admin_cannot_create_student_role_via_users(self, client, admin_headers):
        resp = await client.post(
            "/api/users",
            json={
                "email": "student-x@test.edu",
                "name": "学生",
                "password": "StrongPass1!",
                "role": "CAPTAIN",
            },
            headers=admin_headers,
        )
        assert resp.status_code == 422

    async def test_profile_update_and_password_change(self, client, captain_headers):
        updated = await client.patch(
            "/api/users/me",
            json={"name": "新队长名", "school": "新学校"},
            headers=captain_headers,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["name"] == "新队长名"
        assert updated.json()["school"] == "新学校"

        wrong = await client.post(
            "/api/users/me/password",
            json={"old_password": "wrong-old", "new_password": "NewPassw0rd!"},
            headers=captain_headers,
        )
        assert wrong.status_code == 400

        changed = await client.post(
            "/api/users/me/password",
            json={"old_password": "Passw0rd!", "new_password": "NewPassw0rd!"},
            headers=captain_headers,
        )
        assert changed.status_code == 204

        old_login = await client.post(
            "/api/auth/login", json={"email": "captain@test.edu", "password": "Passw0rd!"}
        )
        assert old_login.status_code == 401
        new_login = await client.post(
            "/api/auth/login", json={"email": "captain@test.edu", "password": "NewPassw0rd!"}
        )
        assert new_login.status_code == 200


class TestRuleProfiles:
    async def test_crud_and_validation(self, client, admin_headers, captain_headers):
        payload = {
            "name": "校赛细则 2026",
            "version": 1,
            "items": [
                {"key": "modeling", "label": "建模", "weight": 50},
                {"key": "solving", "label": "求解", "weight": 50},
            ],
            "aggregation": "MEDIAN",
            "ai_thresholds": {"score_gap": 12},
        }
        created = await client.post("/api/rule-profiles", json=payload, headers=admin_headers)
        assert created.status_code == 201, created.text
        profile = created.json()
        assert profile["aggregation"] == "MEDIAN"
        assert profile["ai_thresholds"]["score_gap"] == 12
        assert len(profile["items"]) == 2

        dup = await client.post("/api/rule-profiles", json=payload, headers=admin_headers)
        assert dup.status_code == 409

        bad_sum = await client.post(
            "/api/rule-profiles",
            json={**payload, "name": "坏权重", "items": [{"key": "a", "weight": 90}]},
            headers=admin_headers,
        )
        assert bad_sum.status_code == 422

        bad_threshold = await client.post(
            "/api/rule-profiles",
            json={**payload, "name": "坏阈值", "ai_thresholds": {"unknown": 1}},
            headers=admin_headers,
        )
        assert bad_threshold.status_code == 422

        listed = await client.get("/api/rule-profiles", headers=captain_headers)
        assert listed.status_code == 200
        assert any(p["id"] == profile["id"] for p in listed.json())

        patched = await client.patch(
            f"/api/rule-profiles/{profile['id']}",
            json={"aggregation": "TRIMMED_MEAN"},
            headers=admin_headers,
        )
        assert patched.status_code == 200
        assert patched.json()["aggregation"] == "TRIMMED_MEAN"

        non_admin = await client.post(
            "/api/rule-profiles", json={**payload, "name": "越权"}, headers=captain_headers
        )
        assert non_admin.status_code == 403

    async def test_bind_profile_and_time_validation(self, client, admin_headers):
        profile = (
            await client.post(
                "/api/rule-profiles",
                json={
                    "name": "绑定用细则",
                    "version": 1,
                    "items": [{"key": "modeling", "weight": 100}],
                },
                headers=admin_headers,
            )
        ).json()

        now = datetime.now(UTC)
        created = await client.post(
            "/api/competitions",
            json={
                "title": "带规则档案赛事",
                "min_team_size": 1,
                "max_team_size": 3,
                "rule_profile_id": profile["id"],
                "registration_opens_at": (now - timedelta(days=1)).isoformat(),
                "registration_closes_at": (now + timedelta(days=1)).isoformat(),
                "submission_opens_at": (now + timedelta(days=2)).isoformat(),
                "submission_closes_at": (now + timedelta(days=3)).isoformat(),
            },
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        assert created.json()["rule_profile_id"] == profile["id"]
        comp_id = created.json()["id"]

        bad_time = await client.post(
            "/api/competitions",
            json={
                "title": "跨阶段时间倒挂",
                "registration_opens_at": (now - timedelta(days=1)).isoformat(),
                "registration_closes_at": (now + timedelta(days=1)).isoformat(),
                "submission_opens_at": (now + timedelta(days=1)).isoformat(),
                "submission_closes_at": (now + timedelta(days=3)).isoformat(),
                "review_closes_at": (now + timedelta(days=2)).isoformat(),
            },
            headers=admin_headers,
        )
        assert bad_time.status_code == 422

        bad_patch = await client.patch(
            f"/api/competitions/{comp_id}",
            json={"submission_closes_at": (now - timedelta(days=1)).isoformat()},
            headers=admin_headers,
        )
        assert bad_patch.status_code == 422

        missing_profile = await client.post(
            "/api/competitions",
            json={"title": "不存在规则", "rule_profile_id": "nope"},
            headers=admin_headers,
        )
        assert missing_profile.status_code == 400


class TestResultsCompletion:
    async def test_recheck_revised_score_enters_aggregation_and_revisions(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        comp_id, sub_id, judge_id = await prepare_reviewable(
            client, admin_headers, captain_headers
        )
        task_resp = await client.post(
            "/api/review-tasks",
            json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
            headers=admin_headers,
        )
        task_id = task_resp.json()["id"]
        await client.post(
            f"/api/review-tasks/{task_id}/score",
            json={
                "dimension": {"modeling": 80, "solving": 80, "writing": 80},
                "comment": "初评模型与求解均有改进空间，建议补充验证。",
            },
            headers=judge_headers,
        )
        recheck = await client.post(
            f"/api/competitions/{comp_id}/rechecks",
            json={"task_id": task_id, "reason": "对初评分数存在异议，申请复核。"},
            headers=admin_headers,
        )
        recheck_id = recheck.json()["id"]
        decided = await client.post(
            f"/api/rechecks/{recheck_id}/decide",
            json={
                "dimension": {"modeling": 90, "solving": 90, "writing": 90},
                "comment": "复核认为模型创新性被低估，按细则调高分数。",
            },
            headers=admin_headers,
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["revised_total"] == 90.0

        await _transition(client, admin_headers, comp_id, "RESULT_PENDING")
        first = await client.post(
            f"/api/competitions/{comp_id}/results/calculate?reason=申诉复核后重算",
            headers=admin_headers,
        )
        assert first.status_code == 200, first.text
        assert first.json()["results"][0]["final_score"] == 90.0
        assert first.json()["revision_no"] == 1

        second = await client.post(
            f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers
        )
        assert second.json()["revision_no"] == 2

        revisions = await client.get(
            f"/api/competitions/{comp_id}/result-revisions", headers=admin_headers
        )
        assert revisions.status_code == 200
        rows = revisions.json()
        assert len(rows) == 2
        assert rows[0]["revision_no"] == 2
        assert rows[0]["results"][0]["final_score"] == 90.0
        assert rows[1]["reason"] == "申诉复核后重算"


class TestArchiveSnapshot:
    async def test_archive_writes_snapshot_and_downloads(self, client, admin_headers, captain_headers):
        comp_id = await _create_competition(client, admin_headers, title="快照归档测试赛事")
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
        await _team_id(client, comp_id, captain_headers, name="快照测试队")

        archived = await client.post(
            f"/api/competitions/{comp_id}/archive",
            json={"note": "赛事取消，归档留档"},
            headers=admin_headers,
        )
        assert archived.status_code == 200, archived.text
        archive_id = archived.json()["id"]

        denied = await client.get(
            f"/api/competitions/{comp_id}/archive/{archive_id}/content",
            headers=captain_headers,
        )
        assert denied.status_code == 403

        content = await client.get(
            f"/api/competitions/{comp_id}/archive/{archive_id}/content",
            headers=admin_headers,
        )
        assert content.status_code == 200, content.text
        snapshot = content.json()
        assert snapshot["competition"]["id"] == comp_id
        assert snapshot["competition"]["state"] == "ARCHIVED"
        assert len(snapshot["teams"]) == 1
        assert snapshot["teams"][0]["name"] == "快照测试队"
        assert "audit_logs" in snapshot

        missing = await client.get(
            f"/api/competitions/{comp_id}/archive/nope/content", headers=admin_headers
        )
        assert missing.status_code == 404


class TestAppealCompletion:
    async def _prepare(self, client, admin_headers, captain_headers):
        comp_id = await _create_competition(client, admin_headers, title="申诉补全测试赛")
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
        team_id = await _team_id(client, comp_id, captain_headers, name="申诉补全队")
        async with SessionLocal() as session:
            comp = await session.get(Competition, comp_id)
            comp.state = CompetitionState.RESULT_PUBLISHED.value
            await session.commit()
        appeal = await client.post(
            "/api/appeals",
            json={
                "competition_id": comp_id,
                "team_id": team_id,
                "reason": "对最终成绩有异议，申请复核模型求解部分得分。",
            },
            headers=captain_headers,
        )
        assert appeal.status_code == 200, appeal.text
        return comp_id, team_id, appeal.json()["id"]

    async def test_window_and_attachment_and_terminal_decision(
        self, client, admin_headers, captain_headers
    ):
        comp_id, _, appeal_id = await self._prepare(client, admin_headers, captain_headers)

        uploaded = await client.post(
            f"/api/appeals/{appeal_id}/attachments",
            files={"file": ("evidence.pdf", b"%PDF-1.4 evidence", "application/pdf")},
            headers=captain_headers,
        )
        assert uploaded.status_code == 201, uploaded.text
        attachment_id = uploaded.json()["id"]
        assert uploaded.json()["display_name"] == "evidence.pdf"

        listed = await client.get(
            f"/api/appeals/{appeal_id}/attachments", headers=captain_headers
        )
        assert listed.status_code == 200
        assert len(listed.json()) == 1

        member_headers = await login(client, "member@test.edu")
        forbidden = await client.get(
            f"/api/appeals/{appeal_id}/attachments", headers=member_headers
        )
        assert forbidden.status_code == 403

        download = await client.get(
            f"/api/appeals/{appeal_id}/attachments/{attachment_id}/download",
            headers=admin_headers,
        )
        assert download.status_code == 200
        assert download.content == b"%PDF-1.4 evidence"

        bad_ext = await client.post(
            f"/api/appeals/{appeal_id}/attachments",
            files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
            headers=captain_headers,
        )
        assert bad_ext.status_code == 415

        decided = await client.post(
            f"/api/appeals/{appeal_id}/decide",
            json={"decision": "ACCEPTED", "resolution": "复核确认评分有误，予以修正。"},
            headers=admin_headers,
        )
        assert decided.status_code == 200, decided.text
        again = await client.post(
            f"/api/appeals/{appeal_id}/decide",
            json={"decision": "REJECTED", "resolution": "尝试二次改判以验证终局性。"},
            headers=admin_headers,
        )
        assert again.status_code == 409

        # 申诉窗口：未开放与已过期均应拒绝
        comp2 = await _create_competition(client, admin_headers, title="申诉窗口测试赛")
        await _transition(client, admin_headers, comp2, "REGISTRATION_OPEN")
        team2 = await _team_id(client, comp2, captain_headers, name="窗口测试队")
        async with SessionLocal() as session:
            comp = await session.get(Competition, comp2)
            comp.state = CompetitionState.RESULT_PUBLISHED.value
            comp.appeal_opens_at = datetime.now(UTC) + timedelta(days=1)
            comp.appeal_closes_at = datetime.now(UTC) + timedelta(days=2)
            await session.commit()
        early = await client.post(
            "/api/appeals",
            json={
                "competition_id": comp2,
                "team_id": team2,
                "reason": "申诉期尚未开放时提交的申诉请求测试。",
            },
            headers=captain_headers,
        )
        assert early.status_code == 409
        assert "尚未开放" in early.json()["detail"]

        async with SessionLocal() as session:
            comp = await session.get(Competition, comp2)
            comp.appeal_opens_at = datetime.now(UTC) - timedelta(days=2)
            comp.appeal_closes_at = datetime.now(UTC) - timedelta(days=1)
            await session.commit()
        late = await client.post(
            "/api/appeals",
            json={
                "competition_id": comp2,
                "team_id": team2,
                "reason": "申诉期已经截止后提交的申诉请求测试。",
            },
            headers=captain_headers,
        )
        assert late.status_code == 409
        assert "截止" in late.json()["detail"]


class TestSubmissionOverride:
    async def test_admin_override_after_deadline_requires_reason(
        self, client, admin_headers, captain_headers
    ):
        now = datetime.now(UTC)
        comp_id = await _create_competition(
            client,
            admin_headers,
            title="特批提交测试赛",
            submission_opens_at=(now - timedelta(hours=2)).isoformat(),
            submission_closes_at=(now + timedelta(hours=2)).isoformat(),
        )
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
        team_id = await _team_id(client, comp_id, captain_headers, name="特批测试队")
        enr = await client.post(
            "/api/enrollments",
            json={"competition_id": comp_id, "team_id": team_id},
            headers=captain_headers,
        )
        enr_id = enr.json()["id"]
        await client.post(
            f"/api/enrollments/{enr_id}/review",
            json={"status": "APPROVED"},
            headers=admin_headers,
        )
        for target in ("REGISTRATION_CLOSED", "QUALIFICATION_REVIEW", "RUNNING", "SUBMISSION_OPEN"):
            assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200
        sub_id = (
            await client.post(
                f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers
            )
        ).json()["id"]
        await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("paper.pdf", b"%PDF content", "application/pdf")},
            headers=captain_headers,
        )

        # 截止后普通提交通道关闭
        async with SessionLocal() as session:
            comp = await session.get(Competition, comp_id)
            comp.submission_closes_at = now - timedelta(hours=1)
            await session.commit()

        normal = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert normal.status_code == 409

        forbidden = await client.post(
            f"/api/submissions/{sub_id}/admin-override-submit",
            json={"reason": "队长提交系统故障"},
            headers=captain_headers,
        )
        assert forbidden.status_code == 403

        short = await client.post(
            f"/api/submissions/{sub_id}/admin-override-submit",
            json={"reason": "短"},
            headers=admin_headers,
        )
        assert short.status_code == 422

        ok = await client.post(
            f"/api/submissions/{sub_id}/admin-override-submit",
            json={"reason": "网络故障导致截止前未能提交，经核查同意补交"},
            headers=admin_headers,
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["status"] == "SUBMITTED"

        again = await client.post(
            f"/api/submissions/{sub_id}/admin-override-submit",
            json={"reason": "重复特批应当被拒绝"},
            headers=admin_headers,
        )
        assert again.status_code == 409

        logs = await client.get(
            "/api/audit",
            params={"object_id": sub_id, "action": "SUBMIT"},
            headers=admin_headers,
        )
        assert any("经核查同意补交" in (log.get("reason") or "") for log in logs.json())


class TestTeamAndEnrollmentCompletion:
    async def test_team_maintenance_and_enrollment_resubmit(
        self, client, admin_headers, captain_headers
    ):
        comp_id = await _create_competition(client, admin_headers, title="队伍维护测试赛")
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
        team_id = await _team_id(client, comp_id, captain_headers, name="维护测试队")

        patched = await client.patch(
            f"/api/teams/{team_id}",
            json={"name": "维护测试队改", "school": "新学校"},
            headers=captain_headers,
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["name"] == "维护测试队改"

        added = await client.post(
            f"/api/teams/{team_id}/members",
            json={"email": "member@test.edu", "role_in_team": "MEMBER"},
            headers=captain_headers,
        )
        assert added.status_code == 200, added.text
        member_row = [m for m in added.json()["members"] if m["email"] == "member@test.edu"][0]

        enr = await client.post(
            "/api/enrollments",
            json={"competition_id": comp_id, "team_id": team_id},
            headers=captain_headers,
        )
        enr_id = enr.json()["id"]
        await client.post(
            f"/api/enrollments/{enr_id}/review",
            json={"status": "NEEDS_INFO", "comment": "请补充队员学生证信息"},
            headers=admin_headers,
        )
        resubmitted = await client.post(
            f"/api/enrollments/{enr_id}/resubmit", headers=captain_headers
        )
        assert resubmitted.status_code == 200, resubmitted.text
        assert resubmitted.json()["status"] == "PENDING"

        removed = await client.delete(
            f"/api/teams/{team_id}/members/{member_row['user_id']}",
            headers=captain_headers,
        )
        assert removed.status_code == 204

        await client.post(
            f"/api/teams/{team_id}/members",
            json={"email": "member@test.edu", "role_in_team": "MEMBER"},
            headers=captain_headers,
        )
        transferred = await client.post(
            f"/api/teams/{team_id}/transfer-captain",
            json={"user_id": member_row["user_id"]},
            headers=captain_headers,
        )
        assert transferred.status_code == 200, transferred.text
        roles = {m["email"]: m["role_in_team"] for m in transferred.json()["members"]}
        assert roles["member@test.edu"] == "CAPTAIN"
        assert roles["captain@test.edu"] == "MEMBER"


class TestExpertProgress:
    async def test_progress_by_expert(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        comp_id, sub_id, judge_id = await prepare_reviewable(
            client, admin_headers, captain_headers
        )
        task_resp = await client.post(
            "/api/review-tasks",
            json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
            headers=admin_headers,
        )
        task_id = task_resp.json()["id"]
        await client.post(
            f"/api/review-tasks/{task_id}/score",
            json={
                "dimension": {"modeling": 85, "solving": 85, "writing": 85},
                "comment": "评分完成，模型过程清晰，论文结构完整。",
            },
            headers=judge_headers,
        )

        resp = await client.get(
            f"/api/competitions/{comp_id}/review-progress/by-expert",
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        rows = resp.json()
        assert len(rows) == 1
        assert rows[0]["reviewer_id"] == judge_id
        assert rows[0]["total_tasks"] == 1
        assert rows[0]["submitted"] == 1
        assert rows[0]["completion_rate"] == 1.0

        denied = await client.get(
            f"/api/competitions/{comp_id}/review-progress/by-expert",
            headers=captain_headers,
        )
        assert denied.status_code == 403


class TestScheduledNotifications:
    async def test_scheduled_notification_hidden_until_due_and_dispatch(
        self, client, admin_headers, captain_headers
    ):
        me = await client.get("/api/auth/me", headers=captain_headers)
        captain_id = me.json()["id"]
        scheduled = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        created = await client.post(
            "/api/notifications",
            json={
                "recipient_id": captain_id,
                "title": "定时提醒测试",
                "body": "这是一条尚未到发送时间的通知",
                "scheduled_at": scheduled,
            },
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        note = created.json()[0]
        assert note["status"] == "PENDING"
        note_id = note["id"]

        before = await client.get("/api/notifications/mine", headers=captain_headers)
        assert all(n["id"] != note_id for n in before.json())

        async with SessionLocal() as session:
            row = (
                await session.execute(select(Notification).where(Notification.id == note_id))
            ).scalar_one()
            row.scheduled_at = datetime.now(UTC) - timedelta(minutes=1)
            await session.commit()

        dispatched = await client.post("/api/notifications/dispatch", headers=admin_headers)
        assert dispatched.status_code == 200, dispatched.text
        assert dispatched.json()["dispatched"] >= 1

        after = await client.get("/api/notifications/mine", headers=captain_headers)
        found = [n for n in after.json() if n["id"] == note_id]
        assert len(found) == 1
        assert found[0]["status"] == "SENT"
