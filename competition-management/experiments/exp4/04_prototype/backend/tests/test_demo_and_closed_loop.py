"""闭环功能与实战演示赛种子的端到端测试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.constants import CompetitionState
from app.db.seed import DEMO_RUNNING_COMPETITION_TITLE, seed_if_empty
from app.db.session import SessionLocal
from app.models import Competition
from tests.conftest import login
from tests.test_flow import _create_competition, _transition


class TestCompetitionCrudAndAnnouncements:
    async def test_competition_crud_and_delete_guards(
        self, client, admin_headers, captain_headers
    ):
        created = await client.post(
            "/api/competitions",
            json={
                "title": "草稿可删赛事",
                "edition": "2026 测试",
                "organizer": "教务处",
                "min_team_size": 1,
                "max_team_size": 3,
            },
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        comp_id = created.json()["id"]
        assert created.json()["state"] == "DRAFT"

        updated = await client.patch(
            f"/api/competitions/{comp_id}",
            json={"title": "草稿已更新赛事", "description": "补充说明"},
            headers=admin_headers,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["title"] == "草稿已更新赛事"
        assert updated.json()["description"] == "补充说明"

        # 非管理员不能删除
        assert (
            await client.delete(f"/api/competitions/{comp_id}", headers=captain_headers)
        ).status_code == 403

        # 草稿且无报名可删除
        deleted = await client.delete(f"/api/competitions/{comp_id}", headers=admin_headers)
        assert deleted.status_code == 204
        assert (
            await client.get(f"/api/competitions/{comp_id}", headers=admin_headers)
        ).status_code == 404

        # 非草稿不可删除
        open_id = await _create_competition(client, admin_headers, title="已开放报名赛事")
        await _transition(client, admin_headers, open_id, CompetitionState.REGISTRATION_OPEN.value)
        deny_non_draft = await client.delete(f"/api/competitions/{open_id}", headers=admin_headers)
        assert deny_non_draft.status_code == 409

        # 有报名记录的赛事不可删除（先校验报名存在保护）
        team_id = (
            await client.post(
                "/api/teams",
                json={"competition_id": open_id, "name": "不可删除测试队"},
                headers=captain_headers,
            )
        ).json()["id"]
        enr = await client.post(
            "/api/enrollments",
            json={"competition_id": open_id, "team_id": team_id},
            headers=captain_headers,
        )
        assert enr.status_code == 201
        deny_has_enr = await client.delete(f"/api/competitions/{open_id}", headers=admin_headers)
        assert deny_has_enr.status_code == 409
        assert "报名" in deny_has_enr.json()["detail"]

    async def test_announcements_create_and_withdraw(
        self, client, admin_headers, captain_headers
    ):
        comp_id = await _create_competition(client, admin_headers, title="公告测试赛事")
        await _transition(client, admin_headers, comp_id, CompetitionState.REGISTRATION_OPEN.value)

        created = await client.post(
            f"/api/competitions/{comp_id}/announcements",
            json={"title": "赛前须知", "body": "请提前核对报名信息。"},
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        ann_id = created.json()["id"]
        assert created.json()["is_withdrawn"] is False

        listed = await client.get(
            f"/api/competitions/{comp_id}/announcements", headers=captain_headers
        )
        assert listed.status_code == 200
        assert [a["id"] for a in listed.json()] == [ann_id]

        # 非管理员不能撤回
        assert (
            await client.post(
                f"/api/competitions/{comp_id}/announcements/{ann_id}/withdraw",
                headers=captain_headers,
            )
        ).status_code == 403

        withdrawn = await client.post(
            f"/api/competitions/{comp_id}/announcements/{ann_id}/withdraw",
            headers=admin_headers,
        )
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["is_withdrawn"] is True

        listed_after = await client.get(
            f"/api/competitions/{comp_id}/announcements", headers=captain_headers
        )
        assert listed_after.status_code == 200
        assert listed_after.json() == []


class TestProblemsAndAttachments:
    async def test_problems_crud_attachments_and_visibility(
        self, client, admin_headers, captain_headers
    ):
        comp_id = await _create_competition(client, admin_headers, title="赛题权限测试赛")
        await _transition(client, admin_headers, comp_id, CompetitionState.REGISTRATION_OPEN.value)

        # 创建已发布题 A 和未发布题 B
        prob_a = (
            await client.post(
                f"/api/competitions/{comp_id}/problems",
                json={
                    "code": "A",
                    "title": "A 题初版",
                    "statement": "初始题干",
                    "is_published": True,
                },
                headers=admin_headers,
            )
        )
        assert prob_a.status_code == 201, prob_a.text
        prob_a_id = prob_a.json()["id"]

        prob_b = (
            await client.post(
                f"/api/competitions/{comp_id}/problems",
                json={
                    "code": "B",
                    "title": "B 题未发布",
                    "statement": "草稿题干",
                    "is_published": False,
                },
                headers=admin_headers,
            )
        )
        assert prob_b.status_code == 201, prob_b.text
        prob_b_id = prob_b.json()["id"]

        # 更新 A 题
        patched = await client.patch(
            f"/api/competitions/{comp_id}/problems/{prob_a_id}",
            json={"title": "A 题终版", "statement": "更新后的题干"},
            headers=admin_headers,
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["title"] == "A 题终版"

        # 上传附件（校验非法扩展名与空文件）
        assert (
            await client.post(
                f"/api/competitions/{comp_id}/problems/{prob_a_id}/attachments",
                files={"file": ("bad.exe", b"MZ", "application/octet-stream")},
                headers=admin_headers,
            )
        ).status_code == 415
        assert (
            await client.post(
                f"/api/competitions/{comp_id}/problems/{prob_a_id}/attachments",
                files={"file": ("empty.csv", b"", "text/csv")},
                headers=admin_headers,
            )
        ).status_code == 400

        att_a_bytes = b"station,demand\nS1,100\nS2,200\n"
        att_a = await client.post(
            f"/api/competitions/{comp_id}/problems/{prob_a_id}/attachments",
            files={"file": ("data_a.csv", att_a_bytes, "text/csv")},
            headers=admin_headers,
        )
        assert att_a.status_code == 201, att_a.text
        att_a_id = att_a.json()["id"]
        assert att_a.json()["display_name"] == "data_a.csv"
        assert att_a.json()["file_size"] == len(att_a_bytes)

        att_b_bytes = b"# draft B attachment\n"
        att_b = await client.post(
            f"/api/competitions/{comp_id}/problems/{prob_b_id}/attachments",
            files={"file": ("draft_b.md", att_b_bytes, "text/markdown")},
            headers=admin_headers,
        )
        assert att_b.status_code == 201, att_b.text
        att_b_id = att_b.json()["id"]

        # 进入 RUNNING 前（当前为 REGISTRATION_OPEN）：非管理员列表为空，下载 403
        stu_list_before = await client.get(
            f"/api/competitions/{comp_id}/problems", headers=captain_headers
        )
        assert stu_list_before.status_code == 200
        assert stu_list_before.json() == []
        assert (
            await client.get(
                f"/api/competitions/{comp_id}/problems/{prob_a_id}/attachments/{att_a_id}/download",
                headers=captain_headers,
            )
        ).status_code == 403

        # 管理员在任何阶段都能看到全部并下载
        admin_list = await client.get(
            f"/api/competitions/{comp_id}/problems", headers=admin_headers
        )
        assert admin_list.status_code == 200
        assert len(admin_list.json()) == 2
        admin_dl = await client.get(
            f"/api/competitions/{comp_id}/problems/{prob_a_id}/attachments/{att_a_id}/download",
            headers=admin_headers,
        )
        assert admin_dl.status_code == 200
        assert admin_dl.content == att_a_bytes

        # 推进到 RUNNING
        for target in (
            CompetitionState.REGISTRATION_CLOSED.value,
            CompetitionState.QUALIFICATION_REVIEW.value,
            CompetitionState.RUNNING.value,
        ):
            assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200

        # RUNNING 后：学生只能看到已发布题 A，下载 A 附件返回 200 且字节完全一致；未发布题 B 仍 403
        stu_list_running = await client.get(
            f"/api/competitions/{comp_id}/problems", headers=captain_headers
        )
        assert stu_list_running.status_code == 200
        assert [p["code"] for p in stu_list_running.json()] == ["A"]
        assert [a["id"] for a in stu_list_running.json()[0]["attachments"]] == [att_a_id]

        dl_a = await client.get(
            f"/api/competitions/{comp_id}/problems/{prob_a_id}/attachments/{att_a_id}/download",
            headers=captain_headers,
        )
        assert dl_a.status_code == 200
        assert dl_a.content == att_a_bytes

        dl_b = await client.get(
            f"/api/competitions/{comp_id}/problems/{prob_b_id}/attachments/{att_b_id}/download",
            headers=captain_headers,
        )
        assert dl_b.status_code == 403

        # 删除附件与赛题
        assert (
            await client.delete(
                f"/api/competitions/{comp_id}/problems/{prob_a_id}/attachments/{att_a_id}",
                headers=admin_headers,
            )
        ).status_code == 204
        assert (
            await client.delete(
                f"/api/competitions/{comp_id}/problems/{prob_b_id}",
                headers=admin_headers,
            )
        ).status_code == 204

        # 归档后不可修改赛题或上传/删除附件
        archived_comp_id = await _create_competition(client, admin_headers, title="归档赛题测试")
        archived_prob = await client.post(
            f"/api/competitions/{archived_comp_id}/problems",
            json={"code": "A", "title": "归档测试题", "statement": "", "is_published": True},
            headers=admin_headers,
        )
        assert archived_prob.status_code == 201
        archived_prob_id = archived_prob.json()["id"]
        trans = await _transition(
            client, admin_headers, archived_comp_id, CompetitionState.ARCHIVED.value, "测试归档"
        )
        assert trans.status_code == 200, trans.text
        assert (
            await client.patch(
                f"/api/competitions/{archived_comp_id}/problems/{archived_prob_id}",
                json={"title": "归档后改名"},
                headers=admin_headers,
            )
        ).status_code == 409
        assert (
            await client.delete(
                f"/api/competitions/{archived_comp_id}/problems/{archived_prob_id}",
                headers=admin_headers,
            )
        ).status_code == 409


class TestRunningSubmissionAndAdminLists:
    async def test_running_submission_flow_and_admin_lists(
        self, client, admin_headers, captain_headers, judge_id
    ):
        now = datetime.now(UTC)
        comp_id = await _create_competition(
            client,
            admin_headers,
            title="进行中提交流程赛",
            submission_opens_at=(now + timedelta(days=1)).isoformat(),
            submission_closes_at=(now + timedelta(days=3)).isoformat(),
        )
        await _transition(client, admin_headers, comp_id, CompetitionState.REGISTRATION_OPEN.value)

        team_id = (
            await client.post(
                "/api/teams",
                json={"competition_id": comp_id, "name": "闭环先锋队", "school": "浙江树人学院"},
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

        # EnrollmentOut 包含 team_name / team_school
        enr_list = await client.get(
            "/api/enrollments", params={"competition_id": comp_id}, headers=admin_headers
        )
        assert enr_list.status_code == 200
        assert enr_list.json()[0]["team_name"] == "闭环先锋队"
        assert enr_list.json()[0]["team_school"] == "浙江树人学院"

        assert (
            await client.post(
                f"/api/enrollments/{enr_id}/review",
                json={"status": "APPROVED"},
                headers=admin_headers,
            )
        ).status_code == 200

        for target in (
            CompetitionState.REGISTRATION_CLOSED.value,
            CompetitionState.QUALIFICATION_REVIEW.value,
            CompetitionState.RUNNING.value,
        ):
            assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200

        # RUNNING 阶段即可创建提交、上传版本、下载自己版本、提交、撤回
        sub_resp = await client.post(
            f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers
        )
        assert sub_resp.status_code == 201, sub_resp.text
        sub_id = sub_resp.json()["id"]

        paper_bytes = b"%PDF-1.4\n% running phase paper content\n"
        ver_resp = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("running_paper.pdf", paper_bytes, "application/pdf")},
            data={"note": "竞赛进行中第一版"},
            headers=captain_headers,
        )
        assert ver_resp.status_code == 201, ver_resp.text
        ver_id = ver_resp.json()["id"]
        assert ver_resp.json()["file_name"] == "running_paper.pdf"
        assert ver_resp.json()["file_size"] == len(paper_bytes)

        # 本队可下载，非本队 403
        own_dl = await client.get(
            f"/api/submissions/{sub_id}/versions/{ver_id}/download", headers=captain_headers
        )
        assert own_dl.status_code == 200
        assert own_dl.content == paper_bytes

        member_headers = await login(client, "member@test.edu")
        assert (
            await client.get(
                f"/api/submissions/{sub_id}/versions/{ver_id}/download", headers=member_headers
            )
        ).status_code == 403

        # 正式提交与撤回
        submitted = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["status"] == "SUBMITTED"

        withdrawn = await client.post(f"/api/submissions/{sub_id}/withdraw", headers=captain_headers)
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["status"] == "WITHDRAWN"

        # 重新提交以便后续分配评审任务
        resubmitted = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert resubmitted.status_code == 200

        # 管理员列表：GET /api/competitions/{id}/submissions 返回 AdminSubmissionItem（含 team_name）
        admin_subs = await client.get(
            f"/api/competitions/{comp_id}/submissions", headers=admin_headers
        )
        assert admin_subs.status_code == 200, admin_subs.text
        assert len(admin_subs.json()) == 1
        item = admin_subs.json()[0]
        assert item["id"] == sub_id
        assert item["team_name"] == "闭环先锋队"
        assert item["team_school"] == "浙江树人学院"
        assert item["version_count"] == 1
        assert item["status"] == "SUBMITTED"

        assert (
            await client.get(
                f"/api/competitions/{comp_id}/submissions", headers=captain_headers
            )
        ).status_code == 403

        # 超过 submission_closes_at 时上传/提交均返回 409
        # 同步把提交开始时间移到更早，避免与截止时间倒挂（时间窗校验要求）
        patched_window = await client.patch(
            f"/api/competitions/{comp_id}",
            json={
                "submission_opens_at": (now - timedelta(hours=2)).isoformat(),
                "submission_closes_at": (now - timedelta(minutes=5)).isoformat(),
            },
            headers=admin_headers,
        )
        assert patched_window.status_code == 200, patched_window.text
        late_upload = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("late.pdf", b"%PDF-late", "application/pdf")},
            headers=captain_headers,
        )
        assert late_upload.status_code == 409
        late_withdraw = await client.post(
            f"/api/submissions/{sub_id}/withdraw", headers=captain_headers
        )
        assert late_withdraw.status_code == 409

        # 推进到 REVIEWING，验证 ReviewTaskOut 含 reviewer_name
        for target in (
            CompetitionState.SUBMISSION_OPEN.value,
            CompetitionState.SUBMISSION_CLOSED.value,
            CompetitionState.REVIEWING.value,
        ):
            assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200

        task_resp = await client.post(
            "/api/review-tasks",
            json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
            headers=admin_headers,
        )
        assert task_resp.status_code == 201, task_resp.text

        tasks = await client.get(
            f"/api/competitions/{comp_id}/review-tasks", headers=admin_headers
        )
        assert tasks.status_code == 200, tasks.text
        assert len(tasks.json()) == 1
        assert tasks.json()[0]["reviewer_name"] == "外校专家"
        assert tasks.json()[0]["reviewer_email"] == "judge@test.edu"


class TestDemoSeedIdempotent:
    async def test_seed_idempotent_and_captain_demo_flow(self, client):
        async with SessionLocal() as session:
            await seed_if_empty(session)
            await session.commit()
            await seed_if_empty(session)
            await session.commit()

            demos = (
                await session.execute(
                    select(Competition).where(
                        Competition.title == DEMO_RUNNING_COMPETITION_TITLE
                    )
                )
            ).scalars().all()
            assert len(demos) == 1
            demo_comp = demos[0]
            assert demo_comp.state == CompetitionState.RUNNING.value

        captain_headers = await login(client, "captain@example.edu")

        # 列出赛题并下载 A/B 附件
        probs_resp = await client.get(
            f"/api/competitions/{demo_comp.id}/problems", headers=captain_headers
        )
        assert probs_resp.status_code == 200, probs_resp.text
        probs = probs_resp.json()
        assert [p["code"] for p in probs] == ["A", "B"]

        for prob in probs:
            assert prob["attachments"], f"{prob['code']} 题应包含演示附件"
            for att in prob["attachments"]:
                dl = await client.get(
                    f"/api/competitions/{demo_comp.id}/problems/{prob['id']}/attachments/{att['id']}/download",
                    headers=captain_headers,
                )
                assert dl.status_code == 200
                assert len(dl.content) == att["file_size"]

        # 获取演示队伍的已通过报名，上传并正式提交论文
        enrs = await client.get(
            "/api/enrollments",
            params={"competition_id": demo_comp.id},
            headers=captain_headers,
        )
        assert enrs.status_code == 200
        assert len(enrs.json()) == 1
        enr = enrs.json()[0]
        assert enr["status"] == "APPROVED"
        assert enr["team_name"] == "树人建模先锋队"

        sub = await client.post(
            f"/api/submissions/by-enrollment/{enr['id']}", headers=captain_headers
        )
        assert sub.status_code == 201, sub.text
        sub_id = sub.json()["id"]

        paper_bytes = b"%PDF-1.4\n% demo submission paper\n"
        ver = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("demo_solution.pdf", paper_bytes, "application/pdf")},
            data={"note": "演示赛参赛论文"},
            headers=captain_headers,
        )
        assert ver.status_code == 201, ver.text

        dl_ver = await client.get(
            f"/api/submissions/{sub_id}/versions/{ver.json()['id']}/download",
            headers=captain_headers,
        )
        assert dl_ver.status_code == 200
        assert dl_ver.content == paper_bytes

        done = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert done.status_code == 200, done.text
        assert done.json()["status"] == "SUBMITTED"
