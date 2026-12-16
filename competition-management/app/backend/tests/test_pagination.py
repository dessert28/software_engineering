"""列表分页与搜索测试。"""

from __future__ import annotations

from tests.test_flow import _create_competition, _transition, prepare_reviewable


async def test_competitions_pagination_and_search(client, admin_headers):
    for suffix in ("A", "B", "C"):
        await _create_competition(
            client, admin_headers, title=f"分页搜索赛 {suffix}", edition="2026 分页"
        )

    page1 = await client.get(
        "/api/competitions",
        params={"q": "分页搜索赛", "limit": 2, "offset": 0},
        headers=admin_headers,
    )
    assert page1.status_code == 200
    rows1 = page1.json()
    assert len(rows1) == 2

    page2 = await client.get(
        "/api/competitions",
        params={"q": "分页搜索赛", "limit": 2, "offset": 2},
        headers=admin_headers,
    )
    assert len(page2.json()) == 1
    assert {r["id"] for r in rows1}.isdisjoint({r["id"] for r in page2.json()})

    none = await client.get(
        "/api/competitions", params={"q": "不存在的赛事名称"}, headers=admin_headers
    )
    assert none.json() == []


async def test_notifications_and_audit_pagination(client, admin_headers, captain_headers):
    me = await client.get("/api/auth/me", headers=captain_headers)
    captain_id = me.json()["id"]
    for i in range(1, 4):
        resp = await client.post(
            "/api/notifications",
            json={"recipient_id": captain_id, "title": f"分页通知 {i}", "body": "正文"},
            headers=admin_headers,
        )
        assert resp.status_code == 201

    page = await client.get(
        "/api/notifications/mine",
        params={"q": "分页通知", "limit": 2, "offset": 0},
        headers=captain_headers,
    )
    assert page.status_code == 200
    assert len(page.json()) == 2
    page2 = await client.get(
        "/api/notifications/mine",
        params={"q": "分页通知", "limit": 2, "offset": 2},
        headers=captain_headers,
    )
    assert len(page2.json()) == 1

    all_page = await client.get(
        "/api/notifications",
        params={"q": "分页通知", "limit": 2},
        headers=admin_headers,
    )
    assert all_page.status_code == 200
    assert len(all_page.json()) == 2

    logs1 = await client.get("/api/audit", params={"limit": 1, "offset": 0}, headers=admin_headers)
    logs2 = await client.get("/api/audit", params={"limit": 1, "offset": 1}, headers=admin_headers)
    assert len(logs1.json()) == 1 and len(logs2.json()) == 1
    assert logs1.json()[0]["id"] != logs2.json()[0]["id"]

    search = await client.get(
        "/api/audit", params={"q": "分页通知", "limit": 10}, headers=admin_headers
    )
    assert search.status_code == 200
    assert search.json() != []


async def test_submissions_review_tasks_and_enrollments_search(
    client, admin_headers, captain_headers, judge_headers
):
    comp_id, sub_id, judge_id = await prepare_reviewable(client, admin_headers, captain_headers)
    task = await client.post(
        "/api/review-tasks",
        json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
        headers=admin_headers,
    )
    assert task.status_code == 201, task.text

    subs = await client.get(
        f"/api/competitions/{comp_id}/submissions",
        params={"q": "评审测试队", "limit": 1},
        headers=admin_headers,
    )
    assert subs.status_code == 200
    assert len(subs.json()) == 1
    no_subs = await client.get(
        f"/api/competitions/{comp_id}/submissions",
        params={"q": "不存在队伍"},
        headers=admin_headers,
    )
    assert no_subs.json() == []

    tasks_ok = await client.get(
        f"/api/competitions/{comp_id}/review-tasks",
        params={"q": "外校专家", "status": "ASSIGNED", "limit": 1},
        headers=admin_headers,
    )
    assert tasks_ok.status_code == 200, tasks_ok.text
    assert len(tasks_ok.json()) == 1
    tasks_none = await client.get(
        f"/api/competitions/{comp_id}/review-tasks",
        params={"q": "查无此人"},
        headers=admin_headers,
    )
    assert tasks_none.json() == []

    # 报名列表搜索与分页：另建一个处于报名开放期的赛事
    comp2 = await _create_competition(
        client, admin_headers, title="报名搜索赛"
    )
    await _transition(client, admin_headers, comp2, "REGISTRATION_OPEN")
    team_name = "分页搜索队伍"
    team = await client.post(
        "/api/teams",
        json={"competition_id": comp2, "name": team_name, "school": "浙江树人学院"},
        headers=captain_headers,
    )
    await client.post(
        "/api/enrollments",
        json={"competition_id": comp2, "team_id": team.json()["id"]},
        headers=captain_headers,
    )
    enr = await client.get(
        "/api/enrollments",
        params={"competition_id": comp2, "q": "分页搜索队伍", "limit": 1},
        headers=admin_headers,
    )
    assert enr.status_code == 200
    assert len(enr.json()) == 1
    enr_none = await client.get(
        "/api/enrollments",
        params={"competition_id": comp2, "q": "不存在队伍"},
        headers=admin_headers,
    )
    assert enr_none.json() == []
