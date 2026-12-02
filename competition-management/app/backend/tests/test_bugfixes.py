"""关键 Bug 与安全/匿名性修复的回归测试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.constants import CompetitionState
from app.db.seed import seed_if_empty
from app.db.session import SessionLocal
from app.models import Competition
from tests.conftest import login
from tests.test_flow import _create_competition, _transition, prepare_reviewable


class TestSeededRuleProfileNoLazyCrash:
    async def test_seeded_competition_full_review_flow_no_missing_greenlet(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        """绑定 RuleProfile 的赛事（含种子赛事）走评审/AI/汇总不触发异步懒加载错误。"""
        async with SessionLocal() as session:
            await seed_if_empty(session)
            await session.commit()

            comp = (
                await session.execute(
                    select(Competition).where(
                        Competition.rule_profile_id.is_not(None),
                        Competition.state == CompetitionState.REGISTRATION_OPEN.value,
                    )
                )
            ).scalars().first()
            assert comp is not None
            comp_id = comp.id

        team = await client.post(
            "/api/teams",
            json={"competition_id": comp_id, "name": "种子细则测试队", "school": "浙江树人学院"},
            headers=captain_headers,
        )
        assert team.status_code == 201, team.text
        team_id = team.json()["id"]
        add_member = await client.post(
            f"/api/teams/{team_id}/members",
            json={"email": "member@test.edu", "role_in_team": "MEMBER"},
            headers=captain_headers,
        )
        assert add_member.status_code == 200, add_member.text
        enr = await client.post(
            "/api/enrollments",
            json={"competition_id": comp_id, "team_id": team_id},
            headers=captain_headers,
        )
        assert enr.status_code == 201, enr.text
        enr_id = enr.json()["id"]
        assert (
            await client.post(
                f"/api/enrollments/{enr_id}/review",
                json={"status": "APPROVED"},
                headers=admin_headers,
            )
        ).status_code == 200

        now = datetime.now(UTC)
        assert (
            await client.patch(
                f"/api/competitions/{comp_id}",
                json={
                    "submission_opens_at": (now - timedelta(hours=1)).isoformat(),
                    "submission_closes_at": (now + timedelta(days=1)).isoformat(),
                },
                headers=admin_headers,
            )
        ).status_code == 200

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
        up = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("seed_paper.md", b"# Summary\n$x=1$\n" * 30, "text/markdown")},
            data={"note": "种子赛事测试版本"},
            headers=captain_headers,
        )
        assert up.status_code == 201, up.text
        assert (
            await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        ).status_code == 200

        for target in (CompetitionState.SUBMISSION_CLOSED.value, CompetitionState.REVIEWING.value):
            assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200

        judges = (await client.get("/api/judges", headers=admin_headers)).json()
        judge_id = [j for j in judges if j["email"] == "judge@test.edu"][0]["id"]
        task_resp = await client.post(
            "/api/review-tasks",
            json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
            headers=admin_headers,
        )
        assert task_resp.status_code == 201, task_resp.text
        task_id = task_resp.json()["id"]

        mat = await client.get(f"/api/review-tasks/{task_id}/material", headers=judge_headers)
        assert mat.status_code == 200, mat.text

        ai_resp = await client.post(f"/api/competitions/{comp_id}/ai/assess", headers=admin_headers)
        assert ai_resp.status_code == 200, ai_resp.text

        score_resp = await client.post(
            f"/api/review-tasks/{task_id}/score",
            json={
                "dimension": {"modeling": 88, "solving": 85, "writing": 90},
                "comment": "逻辑清晰，模型合理且完整。",
            },
            headers=judge_headers,
        )
        assert score_resp.status_code == 200, score_resp.text

        assert (
            await _transition(client, admin_headers, comp_id, CompetitionState.RESULT_PENDING.value)
        ).status_code == 200
        calc = await client.post(
            f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers
        )
        assert calc.status_code == 200, calc.text
        assert calc.json()["computed"] == 1


class TestUploadNoteAndAnonymousDownload:
    async def test_upload_version_persists_multipart_note(
        self, client, admin_headers, captain_headers
    ):
        now = datetime.now(UTC)
        comp_id = await _create_competition(
            client,
            admin_headers,
            submission_opens_at=(now - timedelta(hours=1)).isoformat(),
            submission_closes_at=(now + timedelta(days=1)).isoformat(),
        )
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
        team_id = (
            await client.post(
                "/api/teams",
                json={"competition_id": comp_id, "name": "备注测试队"},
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
        for target in ("REGISTRATION_CLOSED", "QUALIFICATION_REVIEW", "RUNNING", "SUBMISSION_OPEN"):
            await _transition(client, admin_headers, comp_id, target)

        sub_id = (
            await client.post(f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers)
        ).json()["id"]
        up = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("paper.pdf", b"%PDF-1.4 note test", "application/pdf")},
            data={"note": "说明"},
            headers=captain_headers,
        )
        assert up.status_code == 201, up.text
        assert up.json()["note"] == "说明"

        detail = await client.get(f"/api/submissions/{sub_id}", headers=captain_headers)
        assert detail.status_code == 200
        assert detail.json()["versions"][0]["note"] == "说明"

    async def test_material_hides_original_filename_and_allows_assigned_download(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        now = datetime.now(UTC)
        comp_id = await _create_competition(
            client,
            admin_headers,
            submission_opens_at=(now - timedelta(hours=1)).isoformat(),
            submission_closes_at=(now + timedelta(days=1)).isoformat(),
        )
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
        team_id = (
            await client.post(
                "/api/teams",
                json={"competition_id": comp_id, "name": "匿名下载测试队", "school": "浙江树人学院"},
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
        for target in ("REGISTRATION_CLOSED", "QUALIFICATION_REVIEW", "RUNNING", "SUBMISSION_OPEN"):
            await _transition(client, admin_headers, comp_id, target)

        sub_id = (
            await client.post(f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers)
        ).json()["id"]
        raw_bytes = b"%PDF-1.4 anonymous download bytes"
        await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("浙江树人学院_测试队.pdf", raw_bytes, "application/pdf")},
            headers=captain_headers,
        )
        await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        for target in ("SUBMISSION_CLOSED", "REVIEWING"):
            await _transition(client, admin_headers, comp_id, target)

        judges = (await client.get("/api/judges", headers=admin_headers)).json()
        judge_id = [j for j in judges if j["email"] == "judge@test.edu"][0]["id"]
        task = (
            await client.post(
                "/api/review-tasks",
                json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
                headers=admin_headers,
            )
        ).json()

        mat = await client.get(f"/api/review-tasks/{task['id']}/material", headers=judge_headers)
        assert mat.status_code == 200
        body = mat.json()
        assert "浙江树人学院" not in str(body)
        assert "测试队" not in str(body)
        assert body["file_name"] == f"{task['material_ref']}_v1.pdf"

        dl = await client.get(
            f"/api/review-tasks/{task['id']}/material/download", headers=judge_headers
        )
        assert dl.status_code == 200
        assert dl.content == raw_bytes
        disposition = dl.headers.get("content-disposition", "")
        assert "浙江树人学院" not in disposition
        assert f"{task['material_ref']}_v1.pdf" in disposition

        other_judge = await login(client, "judge2@test.edu")
        assert (
            await client.get(
                f"/api/review-tasks/{task['id']}/material/download", headers=other_judge
            )
        ).status_code == 403
        assert (
            await client.get(
                f"/api/review-tasks/{task['id']}/material/download", headers=captain_headers
            )
        ).status_code == 403


class TestPermissionsAndTaskState:
    async def test_replaced_task_cannot_be_scored(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        comp_id, sub_id, judge_id = await prepare_reviewable(
            client, admin_headers, captain_headers
        )
        task_id = (
            await client.post(
                "/api/review-tasks",
                json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
                headers=admin_headers,
            )
        ).json()["id"]

        other = await client.post(
            "/api/judges",
            json={
                "email": "judge_replace@test.edu",
                "name": "替换专家",
                "password": "Passw0rd!",
                "school": "外部高校",
            },
            headers=admin_headers,
        )
        assert other.status_code == 201
        exc = await client.post(
            f"/api/review-tasks/{task_id}/exceptions",
            json={"exception_type": "CONFLICT", "reason": "专家声明回避"},
            headers=admin_headers,
        )
        assert exc.status_code == 201
        res = await client.post(
            f"/api/review-exceptions/{exc.json()['id']}/resolve",
            json={
                "action": "REPLACE",
                "handling_note": "更换评审专家",
                "replacement_reviewer_id": other.json()["id"],
            },
            headers=admin_headers,
        )
        assert res.status_code == 200

        score = await client.post(
            f"/api/review-tasks/{task_id}/score",
            json={
                "dimension": {"modeling": 80, "solving": 80, "writing": 80},
                "comment": "任务已替换不应再提交评分",
            },
            headers=judge_headers,
        )
        assert score.status_code == 409

    async def test_team_detail_and_enrollment_permissions_and_member_info(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        comp_id = await _create_competition(client, admin_headers)
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")

        created = await client.post(
            "/api/teams",
            json={"competition_id": comp_id, "name": "权限边界队"},
            headers=captain_headers,
        )
        assert created.status_code == 201
        team_id = created.json()["id"]

        added = await client.post(
            f"/api/teams/{team_id}/members",
            json={"email": "member@test.edu", "role_in_team": "MEMBER"},
            headers=captain_headers,
        )
        assert added.status_code == 200
        assert any(
            m["email"] == "member@test.edu" and m["name"] == "队员"
            for m in added.json()["members"]
        )

        assert (await client.get(f"/api/teams/{team_id}", headers=judge_headers)).status_code == 403

        member_headers = await login(client, "member@test.edu")
        detail = await client.get(f"/api/teams/{team_id}", headers=member_headers)
        assert detail.status_code == 200
        assert any(
            m["email"] == "captain@test.edu" and m["name"] == "队长"
            for m in detail.json()["members"]
        )

        mine = await client.get("/api/teams", headers=member_headers)
        assert mine.status_code == 200
        assert any(m["email"] == "captain@test.edu" for m in mine.json()[0]["members"])

        assert (
            await client.post(
                "/api/enrollments",
                json={"competition_id": comp_id, "team_id": team_id},
                headers=member_headers,
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/enrollments",
                json={"competition_id": comp_id, "team_id": team_id},
                headers=judge_headers,
            )
        ).status_code == 403

    async def test_draft_competition_hidden_from_non_admin(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        draft_id = await _create_competition(client, admin_headers, title="隐藏草稿赛事")
        open_id = await _create_competition(client, admin_headers, title="公开报名赛事")
        await _transition(client, admin_headers, open_id, "REGISTRATION_OPEN")

        cap_list = (await client.get("/api/competitions", headers=captain_headers)).json()
        assert [c["id"] for c in cap_list] == [open_id]

        admin_list = (await client.get("/api/competitions", headers=admin_headers)).json()
        assert {c["id"] for c in admin_list} == {draft_id, open_id}

        assert (
            await client.get(f"/api/competitions/{draft_id}", headers=captain_headers)
        ).status_code == 403
        assert (
            await client.get(f"/api/competitions/{draft_id}", headers=judge_headers)
        ).status_code == 403
        assert (
            await client.get(f"/api/competitions/{draft_id}", headers=admin_headers)
        ).status_code == 200
