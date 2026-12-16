"""下一批补全测试：暂停/自动推进、公告可见范围、通知闭环、成绩发布/申诉联动、MIME/版本回退/LOCKED。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.constants import CompetitionState
from app.db.session import SessionLocal
from app.models import Competition, Submission
from tests.test_flow import _create_competition, _transition, prepare_reviewable


async def _prepare_upload_submission(client, admin_headers, captain_headers, title: str):
    now = datetime.now(UTC)
    comp_id = await _create_competition(
        client,
        admin_headers,
        title=title,
        submission_opens_at=(now - timedelta(hours=1)).isoformat(),
        submission_closes_at=(now + timedelta(days=2)).isoformat(),
    )
    await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
    team_id = (
        await client.post(
            "/api/teams",
            json={"competition_id": comp_id, "name": f"{title}队"},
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
    return comp_id, team_id, sub_id


class TestPauseResume:
    async def test_pause_blocks_operations_and_resume_restores(
        self, client, admin_headers, captain_headers
    ):
        comp_id = await _create_competition(client, admin_headers, title="暂停测试赛事")
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")

        denied = await client.post(
            f"/api/competitions/{comp_id}/pause",
            json={"reason": "系统维护"},
            headers=captain_headers,
        )
        assert denied.status_code == 403

        paused = await client.post(
            f"/api/competitions/{comp_id}/pause",
            json={"reason": "等待场地确认"},
            headers=admin_headers,
        )
        assert paused.status_code == 200, paused.text
        assert paused.json()["is_paused"] is True
        assert paused.json()["pause_reason"] == "等待场地确认"

        team = await client.post(
            "/api/teams",
            json={"competition_id": comp_id, "name": "暂停期队伍"},
            headers=captain_headers,
        )
        assert team.status_code == 409
        assert "暂停" in team.json()["detail"]

        move = await _transition(client, admin_headers, comp_id, "REGISTRATION_CLOSED")
        assert move.status_code == 409
        assert "暂停" in move.json()["detail"]

        twice = await client.post(
            f"/api/competitions/{comp_id}/pause",
            json={"reason": "重复暂停"},
            headers=admin_headers,
        )
        assert twice.status_code == 409

        resumed = await client.post(
            f"/api/competitions/{comp_id}/resume",
            json={"reason": "场地确认完成"},
            headers=admin_headers,
        )
        assert resumed.status_code == 200
        assert resumed.json()["is_paused"] is False
        assert resumed.json()["pause_reason"] is None

        team_ok = await client.post(
            "/api/teams",
            json={"competition_id": comp_id, "name": "恢复后队伍"},
            headers=captain_headers,
        )
        assert team_ok.status_code == 201

        logs = await client.get(
            "/api/audit", params={"object_id": comp_id}, headers=admin_headers
        )
        actions = {r["action"] for r in logs.json()}
        assert {"PAUSE", "RESUME"} <= actions


class TestAutoAdvance:
    async def test_scheduler_advances_due_states_only(self, client, admin_headers):
        now = datetime.now(UTC)
        async with SessionLocal() as session:
            comp_reg = Competition(
                title="自动推进-报名截止",
                state=CompetitionState.REGISTRATION_OPEN.value,
                registration_closes_at=now - timedelta(hours=1),
            )
            comp_running = Competition(
                title="自动推进-进入提交",
                state=CompetitionState.QUALIFICATION_REVIEW.value,
                submission_opens_at=now - timedelta(hours=1),
                submission_closes_at=now + timedelta(hours=5),
            )
            comp_closed = Competition(
                title="自动推进-提交截止",
                state=CompetitionState.SUBMISSION_OPEN.value,
                submission_opens_at=now - timedelta(hours=2),
                submission_closes_at=now - timedelta(minutes=30),
            )
            comp_review = Competition(
                title="自动推进-评审截止",
                state=CompetitionState.REVIEWING.value,
                review_closes_at=now - timedelta(minutes=10),
            )
            comp_appeal = Competition(
                title="自动推进-申诉开放",
                state=CompetitionState.RESULT_PUBLISHED.value,
                appeal_opens_at=now - timedelta(minutes=5),
            )
            comp_paused = Competition(
                title="自动推进-暂停不推进",
                state=CompetitionState.REGISTRATION_OPEN.value,
                registration_closes_at=now - timedelta(hours=1),
                is_paused=True,
                pause_reason="暂停中",
            )
            session.add_all(
                [comp_reg, comp_running, comp_closed, comp_review, comp_appeal, comp_paused]
            )
            await session.commit()
            ids = {
                "reg": comp_reg.id,
                "running": comp_running.id,
                "closed": comp_closed.id,
                "review": comp_review.id,
                "appeal": comp_appeal.id,
                "paused": comp_paused.id,
            }

        resp = await client.post("/api/competitions/auto-advance", headers=admin_headers)
        assert resp.status_code == 200, resp.text
        changes = resp.json()
        moved = {(c["competition_id"], c["from"], c["to"]) for c in changes}
        assert (ids["reg"], "REGISTRATION_OPEN", "REGISTRATION_CLOSED") in moved
        assert (ids["running"], "QUALIFICATION_REVIEW", "RUNNING") in moved
        assert (ids["running"], "RUNNING", "SUBMISSION_OPEN") in moved
        assert (ids["closed"], "SUBMISSION_OPEN", "SUBMISSION_CLOSED") in moved
        assert (ids["review"], "REVIEWING", "RESULT_PENDING") in moved
        assert (ids["appeal"], "RESULT_PUBLISHED", "APPEAL") in moved
        assert all(c["competition_id"] != ids["paused"] for c in changes)

        async with SessionLocal() as session:
            paused = await session.get(Competition, ids["paused"])
            assert paused.state == "REGISTRATION_OPEN"
            appeal = await session.get(Competition, ids["appeal"])
            assert appeal.state == "APPEAL"


class TestAnnouncementVisibility:
    async def test_visible_to_filters_list_and_notifications(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        comp_id = await _create_competition(client, admin_headers, title="公告可见性赛")
        await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")

        judge_only = await client.post(
            f"/api/competitions/{comp_id}/announcements",
            json={"title": "评委须知", "body": "仅评委可见", "visible_to": "JUDGE"},
            headers=admin_headers,
        )
        assert judge_only.status_code == 201, judge_only.text
        student_only = await client.post(
            f"/api/competitions/{comp_id}/announcements",
            json={"title": "学生须知", "body": "仅学生可见", "visible_to": "STUDENT"},
            headers=admin_headers,
        )
        assert student_only.status_code == 201, student_only.text

        invalid = await client.post(
            f"/api/competitions/{comp_id}/announcements",
            json={"title": "坏范围", "body": "x", "visible_to": "HACKER"},
            headers=admin_headers,
        )
        assert invalid.status_code == 422

        judge_list = await client.get(
            f"/api/competitions/{comp_id}/announcements", headers=judge_headers
        )
        judge_titles = [a["title"] for a in judge_list.json()]
        assert "评委须知" in judge_titles
        assert "学生须知" not in judge_titles

        cap_list = await client.get(
            f"/api/competitions/{comp_id}/announcements", headers=captain_headers
        )
        cap_titles = [a["title"] for a in cap_list.json()]
        assert "学生须知" in cap_titles
        assert "评委须知" not in cap_titles

        admin_list = await client.get(
            f"/api/competitions/{comp_id}/announcements", headers=admin_headers
        )
        assert len(admin_list.json()) == 2

        judge_notes = await client.get("/api/notifications/mine", headers=judge_headers)
        judge_note_titles = [n["title"] for n in judge_notes.json()]
        assert any("评委须知" in t for t in judge_note_titles)
        assert not any("学生须知" in t for t in judge_note_titles)

        cap_notes = await client.get("/api/notifications/mine", headers=captain_headers)
        cap_note_titles = [n["title"] for n in cap_notes.json()]
        assert any("学生须知" in t for t in cap_note_titles)
        assert not any("评委须知" in t for t in cap_note_titles)


class TestReviewNotifications:
    async def test_review_reminders_replacement_and_recheck_notify(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        comp_id, sub_id, judge_id = await prepare_reviewable(
            client, admin_headers, captain_headers
        )
        past_due = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        task = await client.post(
            "/api/review-tasks",
            json={
                "competition_id": comp_id,
                "submission_id": sub_id,
                "reviewer_id": judge_id,
                "due_at": past_due,
            },
            headers=admin_headers,
        )
        assert task.status_code == 201, task.text
        task_id = task.json()["id"]

        reminders = await client.post(
            f"/api/competitions/{comp_id}/review-reminders", headers=admin_headers
        )
        assert reminders.status_code == 200, reminders.text
        assert reminders.json()["tasks"] == 1
        assert reminders.json()["overdue"] == 1
        assert reminders.json()["notified"] >= 1

        judge_notes = await client.get("/api/notifications/mine", headers=judge_headers)
        assert any("评审任务提醒" in n["title"] for n in judge_notes.json())

        created_judge = await client.post(
            "/api/judges",
            json={
                "email": "judge3@test.edu",
                "name": "外校替换专家",
                "password": "Passw0rd!",
                "school": "第三高校",
            },
            headers=admin_headers,
        )
        assert created_judge.status_code == 201, created_judge.text
        judge2_id = created_judge.json()["id"]
        judge2_headers = await client.post(
            "/api/auth/login", json={"email": "judge3@test.edu", "password": "Passw0rd!"}
        )
        judge2_token = judge2_headers.json()["access_token"]
        judge2_headers_map = {"Authorization": f"Bearer {judge2_token}"}

        exc = await client.post(
            f"/api/review-tasks/{task_id}/exceptions",
            json={"exception_type": "OVERDUE", "reason": "评审超期，需要更换专家处理"},
            headers=admin_headers,
        )
        assert exc.status_code == 201, exc.text
        resolved = await client.post(
            f"/api/review-exceptions/{exc.json()['id']}/resolve",
            json={
                "action": "REPLACE",
                "handling_note": "更换外校专家继续评审",
                "replacement_reviewer_id": judge2_id,
            },
            headers=admin_headers,
        )
        assert resolved.status_code == 200, resolved.text
        judge2_notes = await client.get("/api/notifications/mine", headers=judge2_headers_map)
        assert any("新的替换评审任务" in n["title"] for n in judge2_notes.json())

        # 复核结论通知：新任务由 judge2 评分后发起复核
        scored = await client.post(
            f"/api/review-tasks/{resolved.json()['new_task']['id']}/score",
            json={
                "dimension": {"modeling": 80, "solving": 80, "writing": 80},
                "comment": "模型建立与求解过程完整，论证清晰。",
            },
            headers=judge2_headers_map,
        )
        assert scored.status_code == 200, scored.text
        recheck = await client.post(
            f"/api/competitions/{comp_id}/rechecks",
            json={"task_id": resolved.json()["new_task"]["id"], "reason": "参赛队申请复核评分细节。"},
            headers=admin_headers,
        )
        recheck_id = recheck.json()["id"]
        decided = await client.post(
            f"/api/rechecks/{recheck_id}/decide",
            json={
                "dimension": {"modeling": 90, "solving": 90, "writing": 90},
                "comment": "复核认为模型创新性被低估，按细则调整总分至 90。",
            },
            headers=admin_headers,
        )
        assert decided.status_code == 200, decided.text
        judge2_notes_after = await client.get(
            "/api/notifications/mine", headers=judge2_headers_map
        )
        assert any("评审复核结论" in n["title"] for n in judge2_notes_after.json())
        cap_notes_after = await client.get("/api/notifications/mine", headers=captain_headers)
        assert any("评审复核结论" in n["title"] for n in cap_notes_after.json())


class TestResultsFlow:
    async def test_publish_advances_state_rejects_duplicate_and_allows_withdraw(
        self, client, admin_headers, captain_headers
    ):
        comp_id, sub_id, judge_id = await prepare_reviewable(
            client, admin_headers, captain_headers
        )
        task = await client.post(
            "/api/review-tasks",
            json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
            headers=admin_headers,
        )
        judge_headers = await client.post(
            "/api/auth/login", json={"email": "judge@test.edu", "password": "Passw0rd!"}
        )
        judge_token = {"Authorization": f"Bearer {judge_headers.json()['access_token']}"}
        await client.post(
            f"/api/review-tasks/{task.json()['id']}/score",
            json={
                "dimension": {"modeling": 90, "solving": 90, "writing": 90},
                "comment": "模型假设合理，求解完整，论文表达规范。",
            },
            headers=judge_token,
        )
        await _transition(client, admin_headers, comp_id, "RESULT_PENDING")
        calc = await client.post(
            f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers
        )
        assert calc.status_code == 200, calc.text
        pub = await client.post(
            f"/api/competitions/{comp_id}/results/publish", headers=admin_headers
        )
        assert pub.status_code == 200, pub.text
        comp = (await client.get(f"/api/competitions/{comp_id}", headers=admin_headers)).json()
        assert comp["state"] == "RESULT_PUBLISHED"

        again = await client.post(
            f"/api/competitions/{comp_id}/results/publish", headers=admin_headers
        )
        assert again.status_code == 409
        assert "已发布" in again.json()["detail"]

        result_id = pub.json()[0]["id"]
        forbidden = await client.post(
            f"/api/competitions/{comp_id}/results/{result_id}/withdraw",
            json={"reason": "无权撤下"},
            headers=captain_headers,
        )
        assert forbidden.status_code == 403

        withdrawn = await client.post(
            f"/api/competitions/{comp_id}/results/{result_id}/withdraw",
            json={"reason": "核对发现成绩录入有误"},
            headers=admin_headers,
        )
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["status"] == "WITHDRAWN"

        cap_results = await client.get(f"/api/competitions/{comp_id}/results", headers=captain_headers)
        assert cap_results.json() == []

        recalc = await client.post(
            f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers
        )
        assert recalc.status_code == 200, recalc.text
        assert recalc.json()["results"][0]["status"] == "DRAFT"

        republished = await client.post(
            f"/api/competitions/{comp_id}/results/publish", headers=admin_headers
        )
        assert republished.status_code == 200, republished.text
        assert republished.json()[0]["status"] == "PUBLISHED"
        cap_results_after = await client.get(
            f"/api/competitions/{comp_id}/results", headers=captain_headers
        )
        assert len(cap_results_after.json()) == 1

    async def test_accepted_appeal_withdraws_result_for_recalculation(
        self, client, admin_headers, captain_headers
    ):
        comp_id, sub_id, judge_id = await prepare_reviewable(
            client, admin_headers, captain_headers
        )
        task = await client.post(
            "/api/review-tasks",
            json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
            headers=admin_headers,
        )
        judge_login = await client.post(
            "/api/auth/login", json={"email": "judge@test.edu", "password": "Passw0rd!"}
        )
        judge_token = {"Authorization": f"Bearer {judge_login.json()['access_token']}"}
        await client.post(
            f"/api/review-tasks/{task.json()['id']}/score",
            json={
                "dimension": {"modeling": 85, "solving": 85, "writing": 85},
                "comment": "评分完成，模型与求解均达到要求。",
            },
            headers=judge_token,
        )
        await _transition(client, admin_headers, comp_id, "RESULT_PENDING")
        await client.post(f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers)
        pub = await client.post(
            f"/api/competitions/{comp_id}/results/publish", headers=admin_headers
        )
        assert pub.status_code == 200

        teams = await client.get("/api/teams", headers=captain_headers)
        team_id = teams.json()[0]["id"]
        appeal = await client.post(
            "/api/appeals",
            json={
                "competition_id": comp_id,
                "team_id": team_id,
                "reason": "对模型求解部分评分有异议，申请复核成绩。",
            },
            headers=captain_headers,
        )
        assert appeal.status_code == 200, appeal.text
        decided = await client.post(
            f"/api/appeals/{appeal.json()['id']}/decide",
            json={"decision": "ACCEPTED", "resolution": "接受申诉，撤下成绩并重新复核。"},
            headers=admin_headers,
        )
        assert decided.status_code == 200, decided.text

        admin_all = await client.get(
            f"/api/competitions/{comp_id}/results/all", headers=admin_headers
        )
        assert admin_all.json()[0]["status"] == "WITHDRAWN"
        cap_results = await client.get(f"/api/competitions/{comp_id}/results", headers=captain_headers)
        assert cap_results.json() == []

        recalc = await client.post(
            f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers
        )
        assert recalc.status_code == 200, recalc.text
        republish = await client.post(
            f"/api/competitions/{comp_id}/results/publish", headers=admin_headers
        )
        assert republish.status_code == 200, republish.text
        cap_after = await client.get(f"/api/competitions/{comp_id}/results", headers=captain_headers)
        assert len(cap_after.json()) == 1


class TestSubmissionCompletion:
    async def test_mime_validation_version_rollback_and_locked_state(
        self, client, admin_headers, captain_headers
    ):
        comp_id, _, sub_id = await _prepare_upload_submission(
            client, admin_headers, captain_headers, "提交补全赛"
        )

        mismatched = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("paper.pdf", b"%PDF-1.4 content", "text/plain")},
            headers=captain_headers,
        )
        assert mismatched.status_code == 415
        assert "Content-Type" in mismatched.json()["detail"]

        v1 = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("v1.pdf", b"%PDF-1.4 v1", "application/pdf")},
            headers=captain_headers,
        )
        v2 = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("v2.pdf", b"%PDF-1.4 v2", "application/pdf")},
            headers=captain_headers,
        )
        assert v1.status_code == 201 and v2.status_code == 201

        activated = await client.post(
            f"/api/submissions/{sub_id}/versions/{v1.json()['id']}/activate",
            headers=captain_headers,
        )
        assert activated.status_code == 200, activated.text
        assert activated.json()["current_version_id"] == v1.json()["id"]

        submitted = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert submitted.status_code == 200
        blocked = await client.post(
            f"/api/submissions/{sub_id}/versions/{v2.json()['id']}/activate",
            headers=captain_headers,
        )
        assert blocked.status_code == 409

        # 进入提交截止阶段：已提交作品自动锁定为 LOCKED
        for target in (
            CompetitionState.SUBMISSION_CLOSED.value,
            CompetitionState.REVIEWING.value,
        ):
            assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200
        sub = await client.get(f"/api/submissions/{sub_id}", headers=captain_headers)
        assert sub.json()["status"] == "LOCKED"

        async with SessionLocal() as session:
            row = await session.get(Submission, sub_id)
            assert row is not None and row.status == "LOCKED"
