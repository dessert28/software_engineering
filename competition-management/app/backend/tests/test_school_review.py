"""提交前学校审核（School Pre-Submission Review）全链路与安全边界测试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.constants import CompetitionState, SchoolReviewStatus
from app.db.seed import DEMO_SCHOOL_REVIEW_COMPETITION_TITLE, seed_if_empty
from app.db.session import SessionLocal
from app.models import Competition, Team, User
from tests.conftest import login
from tests.test_flow import _create_competition, _transition


async def _prepare_school_review_submission(client, admin_headers, captain_headers):
    """创建开启学校审核的赛事，完成建队、报名、通过资格审并推至 SUBMISSION_OPEN。"""
    now = datetime.now(UTC)
    comp_id = await _create_competition(
        client,
        admin_headers,
        title="学校审核闭环测试赛",
        require_school_review=True,
        submission_opens_at=(now - timedelta(hours=2)).isoformat(),
        submission_closes_at=(now + timedelta(hours=70)).isoformat(),
    )
    assert (await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")).status_code == 200

    team_resp = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "校审测试先锋队", "school": "测试理工学院"},
        headers=captain_headers,
    )
    assert team_resp.status_code == 201, team_resp.text
    team_id = team_resp.json()["id"]

    enr_resp = await client.post(
        "/api/enrollments",
        json={"competition_id": comp_id, "team_id": team_id},
        headers=captain_headers,
    )
    assert enr_resp.status_code == 201, enr_resp.text
    enr_id = enr_resp.json()["id"]

    assert (
        await client.post(
            f"/api/enrollments/{enr_id}/review",
            json={"status": "APPROVED", "comment": "资格通过"},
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

    sub_resp = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}",
        headers=captain_headers,
    )
    assert sub_resp.status_code == 201, sub_resp.text
    return comp_id, team_id, sub_resp.json()["id"]


class TestSchoolReviewFlow:
    async def test_school_review_required_blocks_direct_submit_and_completes_loop(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        from app.core.security import hash_password

        async with SessionLocal() as session:
            session.add(
                User(
                    email="teacher@test.edu",
                    name="本校指导教师",
                    password_hash=hash_password("Passw0rd!"),
                    role="TEACHER",
                    school="测试理工学院",
                    is_active=True,
                    can_review=True,
                )
            )
            await session.commit()
        teacher_headers = await login(client, "teacher@test.edu")
        comp_id, team_id, sub_id = await _prepare_school_review_submission(
            client, admin_headers, captain_headers
        )

        # 未上传版本直接申请学校审核 → 409
        no_ver = await client.post(
            f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
        )
        assert no_ver.status_code == 409

        # 上传 v1
        up1 = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("paper_v1.pdf", b"%PDF-1.4 v1 content", "application/pdf")},
            data={"note": "初稿"},
            headers=captain_headers,
        )
        assert up1.status_code == 201, up1.text
        v1_id = up1.json()["id"]
        assert up1.json()["md5"]

        # 未通过学校审核直接正式提交 → 409
        blocked = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert blocked.status_code == 409
        assert "学校审核" in blocked.json()["detail"]

        # 提交学校审核 → PENDING
        req = await client.post(
            f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
        )
        assert req.status_code == 200, req.text
        assert req.json()["school_review_status"] == SchoolReviewStatus.PENDING.value
        assert req.json()["school_reviewed_version_id"] == v1_id

        # 同版本重复申请校审 → 409
        dup_req = await client.post(
            f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
        )
        assert dup_req.status_code == 409

        # 队长或评审专家越权审核 → 403
        assert (
            await client.post(
                f"/api/submissions/{sub_id}/school-review",
                json={"status": "APPROVED"},
                headers=captain_headers,
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/submissions/{sub_id}/school-review",
                json={"status": "APPROVED"},
                headers=judge_headers,
            )
        ).status_code == 403

        # 教师查看校审队列（teacher@test.edu 同校为 测试理工学院）
        q_teacher = await client.get("/api/submissions/school-review/queue", headers=teacher_headers)
        assert q_teacher.status_code == 200, q_teacher.text
        assert any(row["submission_id"] == sub_id for row in q_teacher.json())

        # 学生/专家无法拉取校审队列 → 403
        assert (
            await client.get("/api/submissions/school-review/queue", headers=captain_headers)
        ).status_code == 403
        assert (
            await client.get("/api/submissions/school-review/queue", headers=judge_headers)
        ).status_code == 403

        # 本校教师下载版本核验 → 200
        dl = await client.get(
            f"/api/submissions/{sub_id}/versions/{v1_id}/download",
            headers=teacher_headers,
        )
        assert dl.status_code == 200
        assert dl.content == b"%PDF-1.4 v1 content"

        # 退回时理由不足 4 字 → 400
        bad_rej = await client.post(
            f"/api/submissions/{sub_id}/school-review",
            json={"status": "REJECTED", "comment": "不行"},
            headers=teacher_headers,
        )
        assert bad_rej.status_code == 400

        # 退回并给出理由 → REJECTED
        rej = await client.post(
            f"/api/submissions/{sub_id}/school-review",
            json={"status": "REJECTED", "comment": "第 2 页页眉残留学校名称，请脱敏后重传"},
            headers=teacher_headers,
        )
        assert rej.status_code == 200, rej.text
        assert rej.json()["school_review_status"] == SchoolReviewStatus.REJECTED.value

        # 上传 v2 → 校审状态自动重置为 NOT_SUBMITTED，必须重新送审
        up2 = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("paper_v2.pdf", b"%PDF-1.4 v2 anonymized", "application/pdf")},
            data={"note": "已去除页眉校名"},
            headers=captain_headers,
        )
        assert up2.status_code == 201
        v2_id = up2.json()["id"]

        sub_after_v2 = await client.get(f"/api/submissions/{sub_id}", headers=captain_headers)
        assert sub_after_v2.json()["school_review_status"] == SchoolReviewStatus.NOT_SUBMITTED.value
        assert sub_after_v2.json()["school_reviewed_version_id"] is None

        # 再次申请校审 → 教师通过 → 正式提交成功
        assert (
            await client.post(
                f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
            )
        ).status_code == 200
        app_resp = await client.post(
            f"/api/submissions/{sub_id}/school-review",
            json={"status": "APPROVED", "comment": "已完成脱敏核查，准予正式提交"},
            headers=teacher_headers,
        )
        assert app_resp.status_code == 200, app_resp.text
        assert app_resp.json()["school_review_status"] == SchoolReviewStatus.APPROVED.value
        assert app_resp.json()["school_reviewed_version_id"] == v2_id

        # 防篡改：如果通过后再上传 v3，旧校审失效并拦截正式提交
        up3 = await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("paper_v3.pdf", b"%PDF-1.4 v3 unverified", "application/pdf")},
            headers=captain_headers,
        )
        assert up3.status_code == 201
        v3_id = up3.json()["id"]
        blocked_v3 = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert blocked_v3.status_code == 409

        # v3 重新送审并由管理员兜底通过 → 正式提交成功
        assert (
            await client.post(
                f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
            )
        ).status_code == 200
        assert (
            await client.post(
                f"/api/submissions/{sub_id}/school-review",
                json={"status": "APPROVED", "comment": "复审通过"},
                headers=admin_headers,
            )
        ).status_code == 200

        done = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
        assert done.status_code == 200, done.text
        assert done.json()["status"] == "SUBMITTED"
        assert done.json()["current_version_id"] == v3_id

    async def test_cross_school_teacher_rejected_403(
        self, client, admin_headers, captain_headers
    ):
        comp_id, team_id, sub_id = await _prepare_school_review_submission(
            client, admin_headers, captain_headers
        )
        await client.post(
            f"/api/submissions/{sub_id}/versions",
            files={"file": ("paper.pdf", b"%PDF-1.4 content", "application/pdf")},
            headers=captain_headers,
        )
        await client.post(
            f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
        )

        # 创建一个外校教师
        from app.core.security import hash_password

        async with SessionLocal() as session:
            other_teacher = User(
                email="other_teacher@other.edu",
                name="外校教师",
                password_hash=hash_password("Passw0rd!"),
                role="TEACHER",
                school="外校大学",
                is_active=True,
                can_review=True,
            )
            session.add(other_teacher)
            await session.commit()

        other_headers = await login(client, "other_teacher@other.edu")
        # 外校教师既看队列里没有该队，也不能审核或下载该队文件
        q = await client.get("/api/submissions/school-review/queue", headers=other_headers)
        assert q.status_code == 200
        assert all(row["submission_id"] != sub_id for row in q.json())

        deny_review = await client.post(
            f"/api/submissions/{sub_id}/school-review",
            json={"status": "APPROVED"},
            headers=other_headers,
        )
        assert deny_review.status_code == 403

    async def test_seeded_school_review_demo_competition(self, client):
        async with SessionLocal() as session:
            await seed_if_empty(session)
            await session.commit()
            await seed_if_empty(session)
            await session.commit()

            comp = (
                await session.execute(
                    select(Competition).where(
                        Competition.title == DEMO_SCHOOL_REVIEW_COMPETITION_TITLE
                    )
                )
            ).scalar_one_or_none()
            assert comp is not None
            assert comp.require_school_review is True
            assert comp.state == CompetitionState.SUBMISSION_OPEN.value

        teacher_headers = await login(client, "teacher@example.edu")
        q = await client.get(
            "/api/submissions/school-review/queue",
            params={"school_review_status": "PENDING"},
            headers=teacher_headers,
        )
        assert q.status_code == 200, q.text
        rows = q.json()
        assert any(r["team_name"] == "树人求索建模队" for r in rows)
