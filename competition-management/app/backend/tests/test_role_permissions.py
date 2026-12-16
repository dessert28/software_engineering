"""角色权限回归：严格按 FR 角色列校验队伍、提交、复审与成绩可见性。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.conftest import login
from tests.test_flow import _create_competition, _transition, prepare_reviewable


async def _create_teacher(client, admin_headers, email: str, school: str = "测试大学") -> dict[str, str]:
    created = await client.post(
        "/api/users",
        json={
            "email": email,
            "name": f"教师{email.split('@')[0][-4:]}",
            "password": "Passw0rd!",
            "role": "TEACHER",
            "school": school,
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    return await login(client, email)


async def _setup_team_flow(client, admin_headers, captain_headers):
    now = datetime.now(UTC)
    comp_id = await _create_competition(
        client,
        admin_headers,
        submission_opens_at=(now - timedelta(hours=1)).isoformat(),
        submission_closes_at=(now + timedelta(days=2)).isoformat(),
    )
    assert (await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")).status_code == 200
    team = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "角色权限测试队", "school": "测试大学"},
        headers=captain_headers,
    )
    assert team.status_code == 201, team.text
    team_id = team.json()["id"]
    added = await client.post(
        f"/api/teams/{team_id}/members",
        json={"email": "member@test.edu", "role_in_team": "MEMBER"},
        headers=captain_headers,
    )
    assert added.status_code == 200, added.text

    teacher_headers = await _create_teacher(client, admin_headers, "teacher_role@test.edu", "测试大学")
    advisor = await client.post(
        f"/api/teams/{team_id}/members",
        json={"email": "teacher_role@test.edu", "role_in_team": "ADVISOR"},
        headers=captain_headers,
    )
    assert advisor.status_code == 200, advisor.text
    confirmed = await client.post(
        f"/api/teams/{team_id}/confirm-advisor", headers=teacher_headers
    )
    assert confirmed.status_code == 200, confirmed.text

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
    for target in ("REGISTRATION_CLOSED", "QUALIFICATION_REVIEW", "RUNNING", "SUBMISSION_OPEN"):
        assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200

    return comp_id, team_id, enr_id, teacher_headers


async def test_only_student_accounts_can_create_team(
    client, admin_headers, captain_headers, judge_headers
):
    comp_id = await _create_competition(client, admin_headers)
    await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")
    body = {"competition_id": comp_id, "name": "越权建队"}

    member_headers = await login(client, "member@test.edu")
    teacher_headers = await _create_teacher(client, admin_headers, "teacher_create@test.edu")
    for headers in (admin_headers, judge_headers, teacher_headers):
        resp = await client.post("/api/teams", json=body, headers=headers)
        assert resp.status_code == 403, f"{headers}: {resp.text}"

    ok_captain = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "队长账号建队"},
        headers=captain_headers,
    )
    assert ok_captain.status_code == 201, ok_captain.text

    # 全局 MEMBER 学生账号也可建队，并在该队中成为队长
    ok_member = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "学生账号建队"},
        headers=member_headers,
    )
    assert ok_member.status_code == 201, ok_member.text
    assert any(m["role_in_team"] == "CAPTAIN" for m in ok_member.json()["members"])


async def test_member_account_as_team_captain_can_upload_submit_and_appeal(
    client, admin_headers
):
    """学生账号本次是队员、下次建队即可当队长（队内角色决定权限）。"""
    member_headers = await login(client, "member@test.edu")
    now = datetime.now(UTC)
    comp_id = await _create_competition(
        client,
        admin_headers,
        submission_opens_at=(now - timedelta(hours=1)).isoformat(),
        submission_closes_at=(now + timedelta(days=2)).isoformat(),
    )
    assert (await _transition(client, admin_headers, comp_id, "REGISTRATION_OPEN")).status_code == 200
    team = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "学生新赛事建队"},
        headers=member_headers,
    )
    assert team.status_code == 201, team.text
    team_id = team.json()["id"]
    assert any(m["role_in_team"] == "CAPTAIN" for m in team.json()["members"])

    enr = await client.post(
        "/api/enrollments",
        json={"competition_id": comp_id, "team_id": team_id},
        headers=member_headers,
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
    for target in ("REGISTRATION_CLOSED", "QUALIFICATION_REVIEW", "RUNNING", "SUBMISSION_OPEN"):
        assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200

    sub = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}", headers=member_headers
    )
    assert sub.status_code == 201, sub.text
    sub_id = sub.json()["id"]
    upload = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("paper.pdf", b"member-captain-content", "application/pdf")},
        headers=member_headers,
    )
    assert upload.status_code == 201, upload.text
    submitted = await client.post(f"/api/submissions/{sub_id}/submit", headers=member_headers)
    assert submitted.status_code == 200, submitted.text

    for target in ("SUBMISSION_CLOSED", "REVIEWING", "RESULT_PENDING", "RESULT_PUBLISHED"):
        assert (await _transition(client, admin_headers, comp_id, target)).status_code == 200
    appeal = await client.post(
        "/api/appeals",
        json={
            "competition_id": comp_id,
            "team_id": team_id,
            "reason": "对成绩计算方式有疑问，申请复核。",
        },
        headers=member_headers,
    )
    assert appeal.status_code == 200, appeal.text


async def test_member_submission_permissions_strict_fr(
    client, admin_headers, captain_headers
):
    member_headers = await login(client, "member@test.edu")
    comp_id, _, enr_id, teacher_headers = await _setup_team_flow(
        client, admin_headers, captain_headers
    )

    # 未创建提交记录时，队员不能创建提交单
    denied_create = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}", headers=member_headers
    )
    assert denied_create.status_code == 403

    created = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers
    )
    assert created.status_code == 201, created.text
    sub_id = created.json()["id"]

    v1 = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("v1.pdf", b"v1-content", "application/pdf")},
        headers=captain_headers,
    )
    assert v1.status_code == 201, v1.text
    v2 = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("v2.pdf", b"v2-content", "application/pdf")},
        headers=captain_headers,
    )
    assert v2.status_code == 201, v2.text

    # FR-010：队员可查看提交并管理版本（切换当前版本）
    read = await client.get(f"/api/submissions/{sub_id}", headers=member_headers)
    assert read.status_code == 200, read.text
    switched = await client.post(
        f"/api/submissions/{sub_id}/versions/{v1.json()['id']}/activate",
        headers=member_headers,
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["current_version_id"] == v1.json()["id"]

    # FR-009 / FR-011：上传、送校审、正式提交、撤回仅队长
    upload = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("member.pdf", b"member-content", "application/pdf")},
        headers=member_headers,
    )
    assert upload.status_code == 403, upload.text
    request_review = await client.post(
        f"/api/submissions/{sub_id}/request-school-review", headers=member_headers
    )
    assert request_review.status_code == 403, request_review.text
    submit = await client.post(f"/api/submissions/{sub_id}/submit", headers=member_headers)
    assert submit.status_code == 403, submit.text

    submitted = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
    assert submitted.status_code == 200, submitted.text
    withdraw = await client.post(f"/api/submissions/{sub_id}/withdraw", headers=member_headers)
    assert withdraw.status_code == 403, withdraw.text
    withdrawn = await client.post(f"/api/submissions/{sub_id}/withdraw", headers=captain_headers)
    assert withdrawn.status_code == 200, withdrawn.text

    # 指导教师只读：可查看详情，不可上传/提交
    teacher_read = await client.get(f"/api/submissions/{sub_id}", headers=teacher_headers)
    assert teacher_read.status_code == 200, teacher_read.text
    teacher_upload = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("advisor.pdf", b"advisor-content", "application/pdf")},
        headers=teacher_headers,
    )
    assert teacher_upload.status_code == 403, teacher_upload.text


async def test_judge_cannot_read_published_results(
    client, admin_headers, captain_headers, judge_headers
):
    comp_id, sub_id, judge_id = await prepare_reviewable(
        client, admin_headers, captain_headers
    )
    task_id = (
        await client.post(
            "/api/review-tasks",
            json={
                "competition_id": comp_id,
                "submission_id": sub_id,
                "reviewer_id": judge_id,
            },
            headers=admin_headers,
        )
    ).json()["id"]
    assert (
        await client.post(
            f"/api/review-tasks/{task_id}/score",
            json={
                "dimension": {"modeling": 90, "solving": 90, "writing": 90},
                "comment": "模型假设清晰，求解过程完整，论文表述规范。",
            },
            headers=judge_headers,
        )
    ).status_code == 200
    await _transition(client, admin_headers, comp_id, "RESULT_PENDING")
    assert (
        await client.post(
            f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/competitions/{comp_id}/results/publish", headers=admin_headers
        )
    ).status_code == 200

    denied = await client.get(
        f"/api/competitions/{comp_id}/results", headers=judge_headers
    )
    assert denied.status_code == 403, denied.text
    mine = await client.get(
        f"/api/competitions/{comp_id}/results", headers=captain_headers
    )
    assert mine.status_code == 200, mine.text
    assert len(mine.json()) == 1


async def test_teacher_advisor_can_manage_revision_review(
    client, admin_headers, captain_headers
):
    comp_id, team_id, enr_id, teacher_headers = await _setup_team_flow(
        client, admin_headers, captain_headers
    )
    created = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers
    )
    assert created.status_code == 201, created.text
    sub_id = created.json()["id"]
    version = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("paper.pdf", b"revision-content", "application/pdf")},
        headers=captain_headers,
    )
    assert version.status_code == 201, version.text

    review = await client.post(
        f"/api/competitions/{comp_id}/revision-reviews",
        json={
            "team_id": team_id,
            "submission_id": sub_id,
            "version_id": version.json()["id"],
            "summary": "教师发起版本复审",
        },
        headers=teacher_headers,
    )
    assert review.status_code == 201, review.text
    review_id = review.json()["id"]

    issue = await client.post(
        f"/api/revision-reviews/{review_id}/issues",
        json={"description": "模型假设需要补充说明"},
        headers=teacher_headers,
    )
    assert issue.status_code == 201, issue.text
    issue_id = issue.json()["id"]
    resolved = await client.patch(
        f"/api/revision-issues/{issue_id}",
        json={"status": "RESOLVED", "resolution_note": "已在修改稿中补充"},
        headers=teacher_headers,
    )
    assert resolved.status_code == 200, resolved.text
    detail = await client.get(
        f"/api/revision-reviews/{review_id}", headers=teacher_headers
    )
    assert detail.status_code == 200, detail.text

    # 同校但未绑定的教师不能操作该队复审
    other_headers = await _create_teacher(
        client, admin_headers, "teacher_other@test.edu", "测试大学"
    )
    denied = await client.post(
        f"/api/competitions/{comp_id}/revision-reviews",
        json={
            "team_id": team_id,
            "submission_id": sub_id,
            "version_id": version.json()["id"],
        },
        headers=other_headers,
    )
    assert denied.status_code == 403, denied.text


async def test_same_school_teacher_download_limited_to_school_review(
    client, admin_headers, captain_headers
):
    comp_id, _, enr_id, _ = await _setup_team_flow(client, admin_headers, captain_headers)
    other_teacher = await _create_teacher(
        client, admin_headers, "teacher_school@test.edu", "测试大学"
    )
    created = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers
    )
    sub_id = created.json()["id"]
    version = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("paper.pdf", b"school-review-content", "application/pdf")},
        headers=captain_headers,
    )
    assert version.status_code == 201, version.text
    v1_id = version.json()["id"]

    # 同校非绑定教师：作品未送校审时不可下载
    denied = await client.get(
        f"/api/submissions/{sub_id}/versions/{v1_id}/download", headers=other_teacher
    )
    assert denied.status_code == 403, denied.text

    # 队长送校审后，同校教师可在校审场景下载核验
    req = await client.post(
        f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
    )
    assert req.status_code == 200, req.text
    allowed = await client.get(
        f"/api/submissions/{sub_id}/versions/{v1_id}/download", headers=other_teacher
    )
    assert allowed.status_code == 200, allowed.text
