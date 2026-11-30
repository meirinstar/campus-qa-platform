"""
会话 API 集成测试 — 覆盖 /api/v1/sessions/* 全部端点

验证会话 CRUD 完整链路 + 权限隔离（用户间不可互访）
"""
import pytest


class TestCreateSession:
    """POST /sessions — 创建会话"""

    async def test_create_default_title(self, client, auth_headers):
        """创建会话，默认标题为"新会话" """
        resp = await client.post("/api/v1/sessions", json={}, headers=auth_headers)
        assert resp.status_code == 201
        data = resp.json()
        assert data["title"] == "新会话"
        assert "id" in data
        assert data["message_count"] == 0

    async def test_create_custom_title(self, client, auth_headers):
        """创建带自定义标题的会话"""
        resp = await client.post(
            "/api/v1/sessions",
            json={"title": "iPhone 咨询"},
            headers=auth_headers,
        )
        assert resp.status_code == 201
        assert resp.json()["title"] == "iPhone 咨询"

    async def test_create_without_auth(self, client):
        """未登录创建会话返回 401"""
        resp = await client.post("/api/v1/sessions", json={})
        assert resp.status_code == 401

    async def test_create_title_too_long(self, client, auth_headers):
        """标题过长返回 422"""
        resp = await client.post(
            "/api/v1/sessions",
            json={"title": "A" * 300},
            headers=auth_headers,
        )
        assert resp.status_code == 422


class TestListSessions:
    """GET /sessions — 会话列表"""

    async def test_list_empty(self, client, auth_headers):
        """新用户会话列表为空"""
        resp = await client.get("/api/v1/sessions", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_list_multiple_sessions(self, client, auth_headers):
        """创建多个会话后列表正确"""
        await client.post("/api/v1/sessions", json={"title": "会话1"}, headers=auth_headers)
        await client.post("/api/v1/sessions", json={"title": "会话2"}, headers=auth_headers)

        resp = await client.get("/api/v1/sessions", headers=auth_headers)
        assert resp.status_code == 200
        sessions = resp.json()
        assert len(sessions) == 2
        titles = {s["title"] for s in sessions}
        assert titles == {"会话1", "会话2"}

    async def test_list_ordered_by_updated_at(self, client, auth_headers):
        """列表按更新时间倒序"""
        s1 = await client.post("/api/v1/sessions", json={"title": "先创建"}, headers=auth_headers)
        s2 = await client.post("/api/v1/sessions", json={"title": "后创建"}, headers=auth_headers)

        resp = await client.get("/api/v1/sessions", headers=auth_headers)
        sessions = resp.json()
        assert sessions[0]["title"] == "后创建"  # 最新的在最前面

    async def test_user_isolation(self, client):
        """用户间会话隔离：用户A看不到用户B的会话"""
        # 注册两个用户
        await client.post("/api/v1/auth/register", json={"username": "userA", "password": "passA123"})
        await client.post("/api/v1/auth/register", json={"username": "userB", "password": "passB123"})

        # 用户A登录并创建会话
        respA = await client.post("/api/v1/auth/login", json={"username": "userA", "password": "passA123"})
        headersA = {"Authorization": f"Bearer {respA.json()['access_token']}"}
        await client.post("/api/v1/sessions", json={"title": "A的会话"}, headers=headersA)

        # 用户B登录并查看会话
        respB = await client.post("/api/v1/auth/login", json={"username": "userB", "password": "passB123"})
        headersB = {"Authorization": f"Bearer {respB.json()['access_token']}"}
        resp = await client.get("/api/v1/sessions", headers=headersB)
        assert resp.json() == []  # B 看不到 A 的会话


class TestRenameSession:
    """PATCH /sessions/{id} — 重命名"""

    async def test_rename_success(self, client, auth_headers):
        """成功重命名会话"""
        create_resp = await client.post("/api/v1/sessions", json={}, headers=auth_headers)
        session_id = create_resp.json()["id"]

        resp = await client.patch(
            f"/api/v1/sessions/{session_id}",
            json={"title": "新标题"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["title"] == "新标题"

    async def test_rename_empty_title(self, client, auth_headers):
        """空标题返回 422"""
        create_resp = await client.post("/api/v1/sessions", json={}, headers=auth_headers)
        session_id = create_resp.json()["id"]

        resp = await client.patch(
            f"/api/v1/sessions/{session_id}",
            json={"title": ""},
            headers=auth_headers,
        )
        assert resp.status_code == 422


class TestDeleteSession:
    """DELETE /sessions/{id} — 删除"""

    async def test_delete_success(self, client, auth_headers):
        """成功删除会话"""
        create_resp = await client.post("/api/v1/sessions", json={}, headers=auth_headers)
        session_id = create_resp.json()["id"]

        resp = await client.delete(f"/api/v1/sessions/{session_id}", headers=auth_headers)
        assert resp.status_code == 200
        assert "已删除" in resp.json()["message"]

        # 列表中也应消失
        list_resp = await client.get("/api/v1/sessions", headers=auth_headers)
        ids = [s["id"] for s in list_resp.json()]
        assert session_id not in ids

    async def test_delete_nonexistent(self, client, auth_headers):
        """删除不存在的会话不报错（静默处理）"""
        resp = await client.delete("/api/v1/sessions/nonexistent-id", headers=auth_headers)
        assert resp.status_code == 200

    async def test_cannot_delete_others_session(self, client):
        """不能删除别人的会话"""
        # 用户A创建会话
        await client.post("/api/v1/auth/register", json={"username": "delA", "password": "passA123"})
        respA = await client.post("/api/v1/auth/login", json={"username": "delA", "password": "passA123"})
        headersA = {"Authorization": f"Bearer {respA.json()['access_token']}"}
        create_resp = await client.post("/api/v1/sessions", json={"title": "A的"}, headers=headersA)
        session_id = create_resp.json()["id"]

        # 用户B尝试删除A的会话
        await client.post("/api/v1/auth/register", json={"username": "delB", "password": "passB123"})
        respB = await client.post("/api/v1/auth/login", json={"username": "delB", "password": "passB123"})
        headersB = {"Authorization": f"Bearer {respB.json()['access_token']}"}

        resp = await client.delete(f"/api/v1/sessions/{session_id}", headers=headersB)
        assert resp.status_code == 200  # 静默处理（会话不属于B，不执行删除）

        # A的会话仍然存在
        list_resp = await client.get("/api/v1/sessions", headers=headersA)
        assert any(s["id"] == session_id for s in list_resp.json())


class TestSessionMessages:
    """GET /sessions/{id}/messages — 消息历史"""

    async def test_empty_session_has_no_messages(self, client, auth_headers):
        """新会话没有消息"""
        create_resp = await client.post("/api/v1/sessions", json={}, headers=auth_headers)
        session_id = create_resp.json()["id"]

        resp = await client.get(f"/api/v1/sessions/{session_id}/messages", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == []
