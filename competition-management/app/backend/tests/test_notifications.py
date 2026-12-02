"""测试：站内通知中心（FR-005）。"""

from __future__ import annotations

from tests.conftest import login
from tests.test_flow import _transition, prepare_reviewable


async def _broadcast(client, headers, role="CAPTAIN", **overrides):
    body = {
        "target_role": role,
        "title": "测试通知标题",
        "body": "这是一条测试通知正文",
    }
    body.update(overrides)
    return await client.post("/api/notifications", json=body, headers=headers)


async def _my_id(client, headers) -> str:
    return (await client.get("/api/auth/me", headers=headers)).json()["id"]


class TestSendNotification:
    async def test_admin_broadcast_captain_receives(self, client, admin_headers, captain_headers):
        resp = await _broadcast(client, admin_headers)
        assert resp.status_code == 201, resp.text
        created = resp.json()
        assert len(created) == 1
        assert created[0]["target_role"] == "CAPTAIN"
        assert created[0]["recipient_id"] is None
        assert created[0]["status"] == "SENT"
        assert created[0]["channel"] == "IN_APP"

        mine = await client.get("/api/notifications/mine", headers=captain_headers)
        assert mine.status_code == 200
        assert len(mine.json()) == 1
        assert mine.json()[0]["title"] == "测试通知标题"

        count = await client.get("/api/notifications/mine/unread-count", headers=captain_headers)
        assert count.status_code == 200
        assert count.json() == {"count": 1}

    async def test_direct_recipient(self, client, admin_headers, captain_headers):
        captain_id = await _my_id(client, captain_headers)
        resp = await client.post(
            "/api/notifications",
            json={
                "recipient_id": captain_id,
                "title": "指定收件人通知",
                "body": "只有队长能看到",
            },
            headers=admin_headers,
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()[0]["recipient_id"] == captain_id
        assert resp.json()[0]["target_role"] is None

        mine = await client.get("/api/notifications/mine", headers=captain_headers)
        assert len(mine.json()) == 1

    async def test_non_admin_cannot_create(self, client, captain_headers):
        resp = await _broadcast(client, captain_headers)
        assert resp.status_code == 403

    async def test_requires_recipient_or_role(self, client, admin_headers):
        resp = await client.post(
            "/api/notifications",
            json={"title": "无收件人通知", "body": "正文"},
            headers=admin_headers,
        )
        assert resp.status_code == 400

    async def test_unknown_recipient_returns_404(self, client, admin_headers):
        resp = await client.post(
            "/api/notifications",
            json={"recipient_id": "not-exist", "title": "指定收件人通知", "body": "正文"},
            headers=admin_headers,
        )
        assert resp.status_code == 404

    async def test_send_writes_audit_log(self, client, admin_headers):
        await _broadcast(client, admin_headers)
        logs = await client.get(
            "/api/audit", params={"action": "NOTIFY"}, headers=admin_headers
        )
        assert logs.status_code == 200
        assert len(logs.json()) == 1


class TestReadNotification:
    async def test_mark_read_clears_unread_and_is_idempotent(
        self, client, admin_headers, captain_headers
    ):
        await _broadcast(client, admin_headers)
        nid = (await client.get("/api/notifications/mine", headers=captain_headers)).json()[0]["id"]

        done = await client.post(f"/api/notifications/{nid}/read", headers=captain_headers)
        assert done.status_code == 200, done.text
        assert done.json()["status"] == "READ"
        assert done.json()["read_by"] is not None
        assert done.json()["read_at"] is not None

        count = await client.get("/api/notifications/mine/unread-count", headers=captain_headers)
        assert count.json() == {"count": 0}

        again = await client.post(f"/api/notifications/{nid}/read", headers=captain_headers)
        assert again.status_code == 200
        assert again.json()["status"] == "READ"

    async def test_unread_only_filter(self, client, admin_headers, captain_headers):
        await _broadcast(client, admin_headers, title="第一条通知")
        await _broadcast(client, admin_headers, title="第二条通知")
        mine = (await client.get("/api/notifications/mine", headers=captain_headers)).json()
        assert len(mine) == 2

        first = mine[-1]["id"]
        await client.post(f"/api/notifications/{first}/read", headers=captain_headers)

        unread = await client.get(
            "/api/notifications/mine", params={"unread_only": "true"}, headers=captain_headers
        )
        assert unread.status_code == 200
        assert len(unread.json()) == 1
        assert unread.json()[0]["id"] != first

    async def test_other_user_cannot_mark_my_notification_read(
        self, client, admin_headers, captain_headers
    ):
        captain_id = await _my_id(client, captain_headers)
        made = await client.post(
            "/api/notifications",
            json={"recipient_id": captain_id, "title": "私密通知", "body": "仅队长可读"},
            headers=admin_headers,
        )
        nid = made.json()[0]["id"]

        member_headers = await login(client, "member@test.edu")
        resp = await client.post(f"/api/notifications/{nid}/read", headers=member_headers)
        assert resp.status_code == 403

    async def test_missing_notification_returns_404(self, client, captain_headers):
        resp = await client.post(
            "/api/notifications/no-such-id/read", headers=captain_headers
        )
        assert resp.status_code == 404


class TestAdminList:
    async def test_list_all_and_filters(self, client, admin_headers):
        await _broadcast(client, admin_headers, role="CAPTAIN", title="给队长的通知")
        await _broadcast(client, admin_headers, role="JUDGE", title="给专家的通知")

        all_rows = await client.get("/api/notifications", headers=admin_headers)
        assert all_rows.status_code == 200
        # 队长 1 人 + 专家 2 人（judge / judge2）
        assert len(all_rows.json()) == 3

        captains = await client.get(
            "/api/notifications", params={"role": "CAPTAIN"}, headers=admin_headers
        )
        assert len(captains.json()) == 1
        assert captains.json()[0]["title"] == "给队长的通知"

        judges = await client.get(
            "/api/notifications", params={"role": "JUDGE"}, headers=admin_headers
        )
        assert len(judges.json()) == 2

    async def test_non_admin_cannot_list_all(self, client, captain_headers):
        resp = await client.get("/api/notifications", headers=captain_headers)
        assert resp.status_code == 403

    async def test_unread_only_filter_on_admin_list(
        self, client, admin_headers, captain_headers
    ):
        captain_id = await _my_id(client, captain_headers)
        created = await client.post(
            "/api/notifications",
            json={"recipient_id": captain_id, "title": "第一条私信", "body": "内容1"},
            headers=admin_headers,
        )
        nid = created.json()[0]["id"]
        await client.post(
            "/api/notifications",
            json={"recipient_id": captain_id, "title": "第二条私信", "body": "内容2"},
            headers=admin_headers,
        )
        await client.post(f"/api/notifications/{nid}/read", headers=captain_headers)

        unread = await client.get(
            "/api/notifications", params={"unread_only": "true"}, headers=admin_headers
        )
        assert unread.status_code == 200
        assert [n["title"] for n in unread.json()] == ["第二条私信"]


class TestRecipientsReadAllAllRoleAndDelete:
    async def test_recipients_endpoint_permissions_and_fields(
        self, client, admin_headers, captain_headers
    ):
        assert (
            await client.get("/api/notifications/recipients", headers=captain_headers)
        ).status_code == 403

        resp = await client.get("/api/notifications/recipients", headers=admin_headers)
        assert resp.status_code == 200
        emails = {u["email"]: u for u in resp.json()}
        assert "captain@test.edu" in emails
        assert emails["captain@test.edu"]["name"] == "队长"

    async def test_all_broadcast_creates_independent_per_user_notifications(
        self, client, admin_headers, captain_headers
    ):
        resp = await client.post(
            "/api/notifications",
            json={"target_role": "ALL", "title": "全员停机维护通知", "body": "今晚升级"},
            headers=admin_headers,
        )
        assert resp.status_code == 201, resp.text
        rows = resp.json()
        # conftest 中有 5 个活跃账号，每人一条且带收件人姓名/邮箱
        assert len(rows) == 5
        assert all(r["target_role"] == "ALL" and r["recipient_id"] for r in rows)
        assert all(r["recipient_name"] and r["recipient_email"] for r in rows)

        cap_mine = (await client.get("/api/notifications/mine", headers=captain_headers)).json()
        assert len(cap_mine) == 1
        await client.post(f"/api/notifications/{cap_mine[0]['id']}/read", headers=captain_headers)

        member_headers = await login(client, "member@test.edu")
        mem_count = (
            await client.get("/api/notifications/mine/unread-count", headers=member_headers)
        ).json()
        assert mem_count == {"count": 1}

    async def test_mark_all_read_clears_unread_count(
        self, client, admin_headers, captain_headers
    ):
        captain_id = await _my_id(client, captain_headers)
        await client.post(
            "/api/notifications",
            json={"recipient_id": captain_id, "title": "消息A", "body": "a"},
            headers=admin_headers,
        )
        await _broadcast(client, admin_headers, role="CAPTAIN", title="消息B")

        before = (
            await client.get("/api/notifications/mine/unread-count", headers=captain_headers)
        ).json()
        assert before == {"count": 2}

        res = await client.post("/api/notifications/mine/read-all", headers=captain_headers)
        assert res.status_code == 200, res.text
        assert res.json() == {"updated": 2}

        after = (
            await client.get("/api/notifications/mine/unread-count", headers=captain_headers)
        ).json()
        assert after == {"count": 0}

    async def test_delete_notification_and_audit(
        self, client, admin_headers, captain_headers
    ):
        created = await _broadcast(client, admin_headers, title="待删除通知")
        nid = created.json()[0]["id"]

        assert (
            await client.delete(f"/api/notifications/{nid}", headers=captain_headers)
        ).status_code == 403

        deleted = await client.delete(f"/api/notifications/{nid}", headers=admin_headers)
        assert deleted.status_code == 204
        assert (await client.get("/api/notifications", headers=admin_headers)).json() == []


class TestAutomaticBusinessNotifications:
    async def test_announcement_enrollment_review_and_result_send_notifications(
        self, client, admin_headers, captain_headers, judge_headers
    ):
        comp_id, sub_id, judge_id = await prepare_reviewable(
            client, admin_headers, captain_headers
        )
        await client.post(
            f"/api/competitions/{comp_id}/announcements",
            json={"title": "评审即将开始", "body": "请各队留意后续通知"},
            headers=admin_headers,
        )
        task = (
            await client.post(
                "/api/review-tasks",
                json={"competition_id": comp_id, "submission_id": sub_id, "reviewer_id": judge_id},
                headers=admin_headers,
            )
        ).json()
        await client.post(
            f"/api/review-tasks/{task['id']}/score",
            json={"dimension": {"modeling": 90, "solving": 85, "writing": 88}, "comment": "论证严谨，结论清晰完整。"},
            headers=judge_headers,
        )
        await _transition(client, admin_headers, comp_id, "RESULT_PENDING")
        await client.post(f"/api/competitions/{comp_id}/results/calculate", headers=admin_headers)
        await client.post(f"/api/competitions/{comp_id}/results/publish", headers=admin_headers)

        cap_notes = (await client.get("/api/notifications/mine", headers=captain_headers)).json()
        cap_titles = [n["title"] for n in cap_notes]
        assert any("报名审核结果" in t for t in cap_titles)
        assert any("新公告：评审即将开始" in t for t in cap_titles)
        assert any("成绩已发布" in t for t in cap_titles)

        judge_notes = (await client.get("/api/notifications/mine", headers=judge_headers)).json()
        judge_titles = [n["title"] for n in judge_notes]
        assert any("新评审任务" in t for t in judge_titles)
        assert any("新公告：评审即将开始" in t for t in judge_titles)
