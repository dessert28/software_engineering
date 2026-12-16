"""FR-021：已发布结果向参赛方/教师展示专家评语，且不泄露专家身份。"""

from __future__ import annotations

from tests.conftest import login
from tests.test_flow import _transition, prepare_reviewable


async def test_result_comments_available_only_after_publish_and_to_owner(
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
    comment = "模型假设清晰，求解过程完整，论文表述规范。"
    scored = await client.post(
        f"/api/review-tasks/{task_id}/score",
        json={
            "dimension": {"modeling": 90, "solving": 90, "writing": 90},
            "comment": comment,
        },
        headers=judge_headers,
    )
    assert scored.status_code == 200, scored.text

    await _transition(client, admin_headers, comp_id, "RESULT_PENDING")
    calc = await client.post(
        f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers
    )
    assert calc.status_code == 200, calc.text

    # 草稿阶段：管理员看到结果但评语不暴露；参赛方看不到草稿
    draft_admin = await client.get(
        f"/api/competitions/{comp_id}/results/all", headers=admin_headers
    )
    assert draft_admin.status_code == 200
    assert draft_admin.json()[0]["comments"] == []
    draft_captain = await client.get(
        f"/api/competitions/{comp_id}/results", headers=captain_headers
    )
    assert draft_captain.json() == []

    # 发布后：所属队伍可见评语，且响应中没有专家身份
    published = await client.post(
        f"/api/competitions/{comp_id}/results/publish", headers=admin_headers
    )
    assert published.status_code == 200, published.text

    mine = await client.get(
        f"/api/competitions/{comp_id}/results", headers=captain_headers
    )
    assert mine.status_code == 200, mine.text
    rows = mine.json()
    assert len(rows) == 1
    assert rows[0]["comments"] == [comment]
    assert "judge@test.edu" not in mine.text
    assert "外校专家" not in mine.text

    # 非本队参赛方看不到结果与评语
    member_headers = await login(client, "member@test.edu")
    other = await client.get(
        f"/api/competitions/{comp_id}/results", headers=member_headers
    )
    assert other.status_code == 200
    assert other.json() == []

    all_rows = await client.get(
        f"/api/competitions/{comp_id}/results/all", headers=admin_headers
    )
    assert all_rows.json()[0]["comments"] == [comment]
