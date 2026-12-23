"""论文库 5 类评级赛事接入业务流程测试：学生提交 → 教师校审/查看 → 专家领取匿名评审。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from tests.conftest import login

PAPER = (
    "# 城市共享单车调度优化\n\n"
    "一、摘要\n本文建立需求预测与调度优化模型。\n"
    "二、问题重述\n分析站点潮汐规律。\n"
    "三、模型建立\n目标函数为 $\\min \\sum_i u_i$。\n"
    "四、模型求解\n采用遗传算法求解。\n"
    "五、结论\n模型可降低缺车率。\n"
).encode("utf-8")


async def _create_teacher(client: AsyncClient, admin_headers: dict[str, str]) -> dict[str, str]:
    resp = await client.post(
        "/api/users",
        json={
            "email": "teacher_event@test.edu",
            "name": "赛事校审教师",
            "password": "Passw0rd!",
            "role": "TEACHER",
            "school": "浙江树人学院",
        },
        headers=admin_headers,
    )
    assert resp.status_code in (200, 201), resp.text
    return await login(client, "teacher_event@test.edu")


async def _prepare_submitted_paper(
    client: AsyncClient, admin_headers: dict[str, str], captain_headers: dict[str, str],
    teacher_headers: dict[str, str],
) -> dict[str, str]:
    events = (
        await client.get("/api/competitions?event_only=true", headers=admin_headers)
    ).json()
    assert len(events) == 25
    comp = events[0]
    assert comp["title"] == "2027年浙江树人学院校预赛6月"
    assert comp["state"] == "SUBMISSION_OPEN"

    # 赛事真实日历日期按当月开赛：报名提前 2 个月、报名截止比赛前一天、提交 72h。
    # 当前真实时间距 2027 年 6 月开赛尚早，测试里把该赛事临时调成“竞赛进行中”再走提交链路。
    from app.db.session import SessionLocal
    from app.models import Competition

    async with SessionLocal() as session:
        row = await session.get(Competition, comp["id"])
        assert row is not None
        now = datetime.now(UTC)
        row.registration_opens_at = now - timedelta(days=30)
        row.registration_closes_at = now + timedelta(days=30)
        row.submission_opens_at = now - timedelta(days=1)
        row.submission_closes_at = now + timedelta(days=3)
        await session.commit()

    team = await client.post(
        "/api/teams",
        json={"competition_id": comp["id"], "name": "评级赛事测试队", "school": "浙江树人学院"},
        headers=captain_headers,
    )
    assert team.status_code == 201, team.text
    team_id = team.json()["id"]

    enr = await client.post(
        "/api/enrollments",
        json={"competition_id": comp["id"], "team_id": team_id},
        headers=captain_headers,
    )
    assert enr.status_code == 201, enr.text
    assert enr.json()["status"] == "APPROVED"  # 论文库评级赛事自动通过报名
    enr_id = enr.json()["id"]

    sub = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers
    )
    assert sub.status_code == 201, sub.text
    sub_id = sub.json()["id"]

    ver = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("my_paper.md", PAPER, "text/markdown")},
        headers=captain_headers,
    )
    assert ver.status_code == 201, ver.text

    req = await client.post(
        f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
    )
    assert req.status_code == 200, req.text
    approved = await client.post(
        f"/api/submissions/{sub_id}/school-review",
        json={"status": "APPROVED", "comment": "格式规范，同意提交。"},
        headers=teacher_headers,
    )
    assert approved.status_code == 200, approved.text

    submitted = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
    assert submitted.status_code == 200, submitted.text
    return {"comp_id": comp["id"], "sub_id": sub_id, "version_id": ver.json()["id"]}


async def test_five_event_competitions_are_options_for_all_roles(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
    judge_headers: dict[str, str],
) -> None:
    teacher_headers = await _create_teacher(client, admin_headers)
    for headers in (admin_headers, captain_headers, judge_headers, teacher_headers):
        resp = await client.get("/api/competitions?event_only=true", headers=headers)
        assert resp.status_code == 200, resp.text
        rows = resp.json()
        assert len(rows) == 25
        titles_2027 = [c["title"] for c in rows if c["title"].startswith("2027年")]
        assert titles_2027 == [
            "2027年浙江树人学院校预赛6月",
            "2027年浙江树人学院校决赛6月",
            "2027年数模国赛9月",
            "2027年数模国赛决赛10月",
            "2027年数模美赛1月",
        ]
        # 全部赛事均可直接用于报名/提交
        assert all(c["state"] == "SUBMISSION_OPEN" for c in rows)

        if headers is admin_headers:
            by_title = {c["title"]: c for c in rows}
            # 6 月赛事：4 月 1 日报名开始，5 月 31 日截止，6 月 1 日开赛，提交窗口 72 小时
            june = by_title["2027年浙江树人学院校预赛6月"]
            assert june["registration_opens_at"].startswith("2027-04-01T00:00:00")
            assert june["registration_closes_at"].startswith("2027-05-31T23:59:59")
            assert june["submission_opens_at"].startswith("2027-06-01T08:00:00")
            assert june["submission_closes_at"].startswith("2027-06-04T08:00:00")
            # 9 月国赛：7 月 1 日报名开始，8 月 31 日截止
            sep = by_title["2027年数模国赛9月"]
            assert sep["registration_opens_at"].startswith("2027-07-01T00:00:00")
            assert sep["registration_closes_at"].startswith("2027-08-31T23:59:59")
            # 次年 1 月美赛：上一年 11 月 1 日报名开始，12 月 31 日截止
            jan = by_title["2027年数模美赛1月"]
            assert jan["registration_opens_at"].startswith("2026-11-01T00:00:00")
            assert jan["registration_closes_at"].startswith("2026-12-31T23:59:59")
    # 普通列表同样包含这些赛事（不影响历史数据与既有测试）
    all_rows = (await client.get("/api/competitions", headers=admin_headers)).json()
    assert len(all_rows) == 25


async def test_teacher_sees_submitted_paper_and_can_download(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
) -> None:
    teacher_headers = await _create_teacher(client, admin_headers)
    data = await _prepare_submitted_paper(
        client, admin_headers, captain_headers, teacher_headers
    )

    resp = await client.get(
        f"/api/competitions/{data['comp_id']}/submitted-papers", headers=teacher_headers
    )
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert len(rows) == 1
    paper = rows[0]
    assert paper["submission_id"] == data["sub_id"]
    assert paper["team_name"] == "评级赛事测试队"
    assert paper["team_school"] == "浙江树人学院"
    assert paper["file_name"] == "my_paper.md"
    assert paper["status"] == "SUBMITTED"
    assert paper["content_preview"].startswith("# 城市共享单车调度优化")

    dl = await client.get(
        f"/api/competitions/{data['comp_id']}/submitted-papers/{data['sub_id']}/download",
        headers=teacher_headers,
    )
    assert dl.status_code == 200, dl.text
    assert dl.content == PAPER

    # 学生不能查看教师/专家列表，也不能下载
    deny = await client.get(
        f"/api/competitions/{data['comp_id']}/submitted-papers", headers=captain_headers
    )
    assert deny.status_code == 403
    deny_dl = await client.get(
        f"/api/competitions/{data['comp_id']}/submitted-papers/{data['sub_id']}/download",
        headers=captain_headers,
    )
    assert deny_dl.status_code == 403


async def test_judge_sees_anonymous_pool_claims_and_scores_paper(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
    judge_headers: dict[str, str],
) -> None:
    teacher_headers = await _create_teacher(client, admin_headers)
    data = await _prepare_submitted_paper(
        client, admin_headers, captain_headers, teacher_headers
    )

    pool = await client.get(
        f"/api/competitions/{data['comp_id']}/submitted-papers", headers=judge_headers
    )
    assert pool.status_code == 200, pool.text
    rows = pool.json()
    assert len(rows) == 1
    paper = rows[0]
    # 双盲：专家列表不含队伍名、学校、原始文件名
    assert paper["team_name"] is None
    assert paper["team_school"] is None
    assert paper["file_name"] is None
    assert paper["paper_code"].startswith("PAPER-")
    assert paper["can_review"] is True
    candidate = {
        "competition_id": data["comp_id"],
        "submission_id": data["sub_id"],
    }

    claimed = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=judge_headers
    )
    assert claimed.status_code == 200, claimed.text
    task = claimed.json()
    assert task["submission_id"] == data["sub_id"]
    assert task["competition_id"] == data["comp_id"]
    assert task["material_ref"]

    # 重复领取幂等返回同一任务
    again = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=judge_headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["id"] == task["id"]

    # 列表里出现已领取任务信息
    after_claim = (
        await client.get(
            f"/api/competitions/{data['comp_id']}/submitted-papers", headers=judge_headers
        )
    ).json()[0]
    assert after_claim["my_task_id"] == task["id"]
    assert after_claim["my_task_status"] == "ASSIGNED"
    assert after_claim["material_ref"] == task["material_ref"]

    # 领取后可查看/下载匿名材料（不含队伍身份与原始文件名）
    material = await client.get(
        f"/api/review-tasks/{task['id']}/material", headers=judge_headers
    )
    assert material.status_code == 200, material.text
    body = material.json()
    assert body["problem_code"].startswith("作品编号")
    assert "评级赛事测试队" not in material.text
    assert "my_paper.md" not in material.text

    scored = await client.post(
        f"/api/review-tasks/{task['id']}/score",
        json={
            "dimension": {"modeling": 86, "solving": 82, "writing": 80},
            "comment": "模型假设清晰，求解步骤完整，结论可信。",
        },
        headers=judge_headers,
    )
    assert scored.status_code == 200, scored.text

    final_pool = (
        await client.get(
            f"/api/competitions/{data['comp_id']}/submitted-papers", headers=judge_headers
        )
    ).json()[0]
    assert final_pool["team_name"] is None
    assert final_pool["my_task_status"] == "SUBMITTED"
    assert final_pool["can_review"] is False
    assert "已提交" in (final_pool["block_reason"] or "")

    # 已评分后再领取被拒绝
    denied = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=judge_headers
    )
    assert denied.status_code == 409

    # 同校专家触发回避，不能领取；教师在评审专家池中也不可领取
    same_school = await login(client, "judge2@test.edu")
    conflict_pool = (
        await client.get(
            f"/api/competitions/{data['comp_id']}/submitted-papers", headers=same_school
        )
    ).json()[0]
    assert conflict_pool["can_review"] is False
    assert "回避冲突" in (conflict_pool["block_reason"] or "")
    conflict_claim = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=same_school
    )
    assert conflict_claim.status_code == 409
    teacher_claim = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=teacher_headers
    )
    assert teacher_claim.status_code == 403


async def test_event_demo_seed_provides_submitted_papers(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
) -> None:
    from app.db.seed import seed_if_empty
    from app.db.session import SessionLocal

    async with SessionLocal() as session:
        await seed_if_empty(session)
        await session.commit()
        await seed_if_empty(session)  # 幂等
        await session.commit()

    teacher_headers = await _create_teacher(client, admin_headers)
    events = (
        await client.get("/api/competitions?event_only=true", headers=admin_headers)
    ).json()
    first = events[0]
    assert first["title"] == "2027年浙江树人学院校预赛6月"
    submitted = await client.get(
        f"/api/competitions/{first['id']}/submitted-papers", headers=teacher_headers
    )
    assert submitted.status_code == 200, submitted.text
    rows = submitted.json()
    assert len(rows) == 3
    assert {r["team_name"] for r in rows} == {
        "校预赛·潮汐调度队",
        "校预赛·预测建模队",
        "校预赛·综合评价队",
    }
    assert all(r["content_preview"] for r in rows)
    # 教师端勾选含待校审后：多出 1 篇学生已送审、等待教师审核的作品
    with_pending = await client.get(
        f"/api/competitions/{first['id']}/submitted-papers",
        params={"include_pending": "true"},
        headers=teacher_headers,
    )
    assert with_pending.status_code == 200, with_pending.text
    pending_rows = with_pending.json()
    assert len(pending_rows) == 4
    waiting = next(r for r in pending_rows if r["team_name"] == "校预赛·待校审队")
    assert waiting["status"] == "DRAFT"
    assert waiting["school_review_status"] == "PENDING"
    assert waiting["content_preview"]

    # 未通过教师校审的待审作品不会出现在专家匿名评审池
    judge_headers = await login(client, "judge@example.edu")
    judge_pool = await client.get(
        f"/api/competitions/{first['id']}/submitted-papers", headers=judge_headers
    )
    assert judge_pool.status_code == 200, judge_pool.text
    assert len(judge_pool.json()) == 3
    assert all(r["school_review_status"] == "APPROVED" for r in judge_pool.json())

    # 教师校审队列里还有 1 篇待学校审核的示例作品
    queue = await client.get(
        "/api/submissions/school-review/queue",
        params={"competition_id": first["id"], "school_review_status": "PENDING"},
        headers=teacher_headers,
    )
    assert queue.status_code == 200, queue.text
    assert len(queue.json()) == 1
    assert queue.json()[0]["team_name"] == "校预赛·待校审队"



async def test_expert_pool_gated_by_teacher_school_approval(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
    judge_headers: dict[str, str],
) -> None:
    """专家端只能看到「教师校审通过 + 学生正式提交」的作品。

    覆盖：待校审（DRAFT/PENDING）→ 教师可见可下载、专家不可见；
    管理员特批提交但未过校审（SUBMITTED/PENDING）→ 专家仍不可见、不能领取/分配；
    教师审核通过后 → 专家匿名评审池出现并可领取评阅。
    """
    from sqlalchemy import select

    from app.db.session import SessionLocal
    from app.models import Competition, User

    teacher_headers = await _create_teacher(client, admin_headers)
    events = (
        await client.get("/api/competitions?event_only=true", headers=admin_headers)
    ).json()
    comp = events[0]
    assert comp["title"] == "2027年浙江树人学院校预赛6月"

    async with SessionLocal() as session:
        row = await session.get(Competition, comp["id"])
        assert row is not None
        now = datetime.now(UTC)
        row.registration_opens_at = now - timedelta(days=30)
        row.registration_closes_at = now + timedelta(days=30)
        row.submission_opens_at = now - timedelta(days=1)
        row.submission_closes_at = now + timedelta(days=3)
        await session.commit()
        judge = (
            await session.execute(select(User).where(User.email == "judge@test.edu"))
        ).scalar_one()
        judge_id = judge.id

    team = await client.post(
        "/api/teams",
        json={"competition_id": comp["id"], "name": "校审门槛测试队", "school": "浙江树人学院"},
        headers=captain_headers,
    )
    assert team.status_code == 201, team.text
    enr = await client.post(
        "/api/enrollments",
        json={"competition_id": comp["id"], "team_id": team.json()["id"]},
        headers=captain_headers,
    )
    assert enr.status_code == 201, enr.text
    sub = await client.post(
        f"/api/submissions/by-enrollment/{enr.json()['id']}", headers=captain_headers
    )
    assert sub.status_code == 201, sub.text
    sub_id = sub.json()["id"]

    ver = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("gated_paper.md", PAPER, "text/markdown")},
        headers=captain_headers,
    )
    assert ver.status_code == 201, ver.text
    sent = await client.post(
        f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
    )
    assert sent.status_code == 200, sent.text

    # 1) 学生送审后：教师默认列表不含（未正式提交），含待校审时可看到、可预览、可下载
    default_rows = (
        await client.get(
            f"/api/competitions/{comp['id']}/submitted-papers", headers=teacher_headers
        )
    ).json()
    assert default_rows == []
    pending_rows = (
        await client.get(
            f"/api/competitions/{comp['id']}/submitted-papers",
            params={"include_pending": "true"},
            headers=teacher_headers,
        )
    ).json()
    assert len(pending_rows) == 1
    assert pending_rows[0]["team_name"] == "校审门槛测试队"
    assert pending_rows[0]["school_review_status"] == "PENDING"
    assert pending_rows[0]["content_preview"].startswith("# 城市共享单车调度优化")
    dl = await client.get(
        f"/api/competitions/{comp['id']}/submitted-papers/{sub_id}/download",
        headers=teacher_headers,
    )
    assert dl.status_code == 200, dl.text
    assert dl.content == PAPER

    # 2) 教师尚未审核：专家端完全看不到、不能领取
    candidate = {"competition_id": comp["id"], "submission_id": sub_id}
    assert (
        await client.get(
            f"/api/competitions/{comp['id']}/submitted-papers", headers=judge_headers
        )
    ).json() == []
    early_claim = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=judge_headers
    )
    assert early_claim.status_code == 409

    # 3) 管理员特批提交绕过正式提交环节（SUBMITTED 但仍 PENDING）：专家端仍不可见
    override = await client.post(
        f"/api/submissions/{sub_id}/admin-override-submit",
        json={"reason": "测试绕过校审的边界场景"},
        headers=admin_headers,
    )
    assert override.status_code == 200, override.text
    assert override.json()["status"] == "SUBMITTED"
    assert override.json()["school_review_status"] == "PENDING"
    assert (
        await client.get(
            f"/api/competitions/{comp['id']}/submitted-papers", headers=judge_headers
        )
    ).json() == []
    gated_claim = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=judge_headers
    )
    assert gated_claim.status_code == 409
    assert "学校审核" in gated_claim.json()["detail"]

    # 管理员分配评审任务同样被校审门槛拦截
    async with SessionLocal() as session:
        row = await session.get(Competition, comp["id"])
        assert row is not None
        row.state = "REVIEWING"
        await session.commit()
    assign = await client.post(
        "/api/review-tasks",
        json={
            "competition_id": comp["id"],
            "submission_id": sub_id,
            "reviewer_id": judge_id,
        },
        headers=admin_headers,
    )
    assert assign.status_code == 409
    assert "学校审核" in assign.json()["detail"]

    # 4) 教师审核通过后：专家匿名评审池立刻可见，可领取并查看匿名材料
    approved = await client.post(
        f"/api/submissions/{sub_id}/school-review",
        json={"status": "APPROVED", "comment": "已核查脱敏与结构，准予评阅。"},
        headers=teacher_headers,
    )
    assert approved.status_code == 200, approved.text
    pool = (
        await client.get(
            f"/api/competitions/{comp['id']}/submitted-papers", headers=judge_headers
        )
    ).json()
    assert len(pool) == 1
    assert pool[0]["submission_id"] == sub_id
    assert pool[0]["team_name"] is None
    assert pool[0]["file_name"] is None
    assert pool[0]["school_review_status"] == "APPROVED"
    assert pool[0]["can_review"] is True
    claimed = await client.post(
        "/api/review-tasks/claim", json=candidate, headers=judge_headers
    )
    assert claimed.status_code == 200, claimed.text
    material = await client.get(
        f"/api/review-tasks/{claimed.json()['id']}/material", headers=judge_headers
    )
    assert material.status_code == 200, material.text
    assert "校审门槛测试队" not in material.text

    # 5) 教师列表里该作品显示为「已正式提交 · 校审通过（专家端可评阅）」
    teacher_rows = (
        await client.get(
            f"/api/competitions/{comp['id']}/submitted-papers",
            headers=teacher_headers,
        )
    ).json()
    assert len(teacher_rows) == 1
    assert teacher_rows[0]["status"] == "SUBMITTED"
    assert teacher_rows[0]["school_review_status"] == "APPROVED"


async def test_future_schedule_allows_early_review_submit_and_team_school_default(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
    judge_headers: dict[str, str],
) -> None:
    """赛程显示未来的开赛/提交时间时，SUBMISSION_OPEN 阶段仍可提前送审与正式提交。

    同时验证：学生建队未填学校时默认继承账号学校，同校教师能在学校审核队列看到并审核；
    教师审核通过 + 学生正式提交后，专家匿名评审池才出现该作品。
    """
    now = datetime.now(UTC)
    created = await client.post(
        "/api/competitions",
        json={
            "title": "未来赛程提前送审测试赛",
            "edition": "2026 测试",
            "min_team_size": 1,
            "max_team_size": 3,
            "registration_opens_at": (now - timedelta(days=1)).isoformat(),
            "registration_closes_at": (now + timedelta(days=1)).isoformat(),
            "submission_opens_at": (now + timedelta(days=7)).isoformat(),
            "submission_closes_at": (now + timedelta(days=14)).isoformat(),
            "require_school_review": True,
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    comp_id = created.json()["id"]

    def _transition(target: str):
        return client.post(
            f"/api/competitions/{comp_id}/transition",
            json={"target": target},
            headers=admin_headers,
        )

    assert (await _transition("REGISTRATION_OPEN")).status_code == 200

    teacher_headers = await _create_teacher(client, admin_headers)
    team = await client.post(
        "/api/teams",
        json={"competition_id": comp_id, "name": "未来赛程测试队"},
        headers=captain_headers,
    )
    assert team.status_code == 201, team.text
    assert team.json()["school"] == "浙江树人学院"  # 未填学校 → 继承队长账号学校
    team_id = team.json()["id"]

    enr = await client.post(
        "/api/enrollments",
        json={"competition_id": comp_id, "team_id": team_id},
        headers=captain_headers,
    )
    assert enr.status_code == 201, enr.text
    enr_id = enr.json()["id"]
    approved_enr = await client.post(
        f"/api/enrollments/{enr_id}/review",
        json={"status": "APPROVED", "comment": "资格通过"},
        headers=admin_headers,
    )
    assert approved_enr.status_code == 200, approved_enr.text

    for target in (
        "REGISTRATION_CLOSED",
        "QUALIFICATION_REVIEW",
        "RUNNING",
        "SUBMISSION_OPEN",
    ):
        tr = await _transition(target)
        assert tr.status_code == 200, tr.text

    sub = await client.post(
        f"/api/submissions/by-enrollment/{enr_id}", headers=captain_headers
    )
    assert sub.status_code == 201, sub.text
    sub_id = sub.json()["id"]
    ver = await client.post(
        f"/api/submissions/{sub_id}/versions",
        files={"file": ("early_paper.md", PAPER, "text/markdown")},
        headers=captain_headers,
    )
    assert ver.status_code == 201, ver.text

    # 提交开放时间在 7 天后，但赛事已处于 SUBMISSION_OPEN：允许提前送学校审核
    sent = await client.post(
        f"/api/submissions/{sub_id}/request-school-review", headers=captain_headers
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["school_review_status"] == "PENDING"

    # 同校教师审核队列立即可见（队伍学校继承生效）
    queue = await client.get(
        "/api/submissions/school-review/queue",
        params={"competition_id": comp_id, "school_review_status": "PENDING"},
        headers=teacher_headers,
    )
    assert queue.status_code == 200, queue.text
    assert [r["team_name"] for r in queue.json()] == ["未来赛程测试队"]

    # 教师未审核前专家端看不到
    assert (
        await client.get(
            f"/api/competitions/{comp_id}/submitted-papers", headers=judge_headers
        )
    ).json() == []

    approved = await client.post(
        f"/api/submissions/{sub_id}/school-review",
        json={"status": "APPROVED", "comment": "格式规范、脱敏合规，通过。"},
        headers=teacher_headers,
    )
    assert approved.status_code == 200, approved.text

    # 提交开放时间未到也可正式提交（SUBMISSION_OPEN 且未过截止时间）
    submitted = await client.post(
        f"/api/submissions/{sub_id}/submit", headers=captain_headers
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "SUBMITTED"

    pool = await client.get(
        f"/api/competitions/{comp_id}/submitted-papers", headers=judge_headers
    )
    assert pool.status_code == 200, pool.text
    assert len(pool.json()) == 1
    assert pool.json()[0]["can_review"] is True
