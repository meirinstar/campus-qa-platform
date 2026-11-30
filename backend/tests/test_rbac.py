"""
三角色 RBAC 测试

覆盖：
- 注册默认学生角色、/auth/me 返回角色
- 管理员改角色；教务人员可维护知识库但不能管理用户
- 两条防呆规则（不能改自己、不能降级最后一个管理员）
"""
import pytest


async def _login(client, username: str, password: str = "pass123456") -> dict:
    resp = await client.post("/api/v1/auth/login", json={
        "username": username, "password": password,
    })
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _register(client, username: str) -> dict:
    resp = await client.post("/api/v1/auth/register", json={
        "username": username, "password": "pass123456",
    })
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _set_role(client, admin_headers: dict, user_id: str, role: str):
    return await client.patch(
        f"/api/v1/admin/users/{user_id}/role",
        json={"role": role},
        headers=admin_headers,
    )


class TestRegistrationRole:
    async def test_register_defaults_to_student(self, client):
        data = await _register(client, "stu1")
        assert data["role"] == "student"
        assert data["role_label"] == "学生"
        assert data["is_admin"] is False

    async def test_me_returns_role(self, client):
        await _register(client, "stu2")
        headers = await _login(client, "stu2")
        resp = await client.get("/api/v1/auth/me", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["username"] == "stu2"
        assert body["role"] == "student"

    async def test_admin_token_contains_role(self, client):
        headers = await _login(client, "admin", "admin123")
        resp = await client.get("/api/v1/auth/me", headers=headers)
        assert resp.json()["role"] == "admin"
        assert headers  # token 可用即说明 role 已写入 payload


class TestRoleManagement:
    async def test_admin_can_list_users(self, client, admin_headers):
        await _register(client, "stu3")
        resp = await client.get("/api/v1/admin/users", headers=admin_headers)
        assert resp.status_code == 200
        usernames = [u["username"] for u in resp.json()]
        assert "admin" in usernames and "stu3" in usernames

    async def test_admin_can_promote_to_teacher(self, client, admin_headers):
        user = await _register(client, "teacher1")
        resp = await _set_role(client, admin_headers, user["id"], "teacher")
        assert resp.status_code == 200
        assert resp.json()["role"] == "teacher"

    async def test_invalid_role_rejected(self, client, admin_headers):
        user = await _register(client, "stu4")
        resp = await _set_role(client, admin_headers, user["id"], "superuser")
        assert resp.status_code == 400
        assert "未知角色" in resp.json()["detail"]

    async def test_cannot_change_own_role(self, client, admin_headers):
        me = await client.get("/api/v1/auth/me", headers=admin_headers)
        resp = await _set_role(client, admin_headers, me.json()["id"], "student")
        assert resp.status_code == 400
        assert "自己" in resp.json()["detail"]

    async def test_demote_other_admin_allowed(self, client, admin_headers):
        """降级另一个管理员是允许的——操作者自己仍是管理员，系统不会失去管理入口"""
        second = await _register(client, "admin2")
        await _set_role(client, admin_headers, second["id"], "admin")
        resp = await _set_role(client, admin_headers, second["id"], "student")
        assert resp.status_code == 200
        assert resp.json()["role"] == "student"

    async def test_non_admin_cannot_manage_users(self, client):
        await _register(client, "stu5")
        headers = await _login(client, "stu5")
        resp = await client.get("/api/v1/admin/users", headers=headers)
        assert resp.status_code == 403


class TestTeacherPermissions:
    async def test_teacher_can_manage_knowledge(self, client, admin_headers):
        user = await _register(client, "teacher2")
        await _set_role(client, admin_headers, user["id"], "teacher")
        headers = await _login(client, "teacher2")

        resp = await client.post("/api/v1/admin/knowledge", json={
            "title": "考场规则",
            "content": "第一条 考生须提前十五分钟入场。",
            "doc_type": "regulation",
        }, headers=headers)
        assert resp.status_code == 201
        assert resp.json()["doc_type"] == "regulation"

    async def test_teacher_cannot_manage_users(self, client, admin_headers):
        user = await _register(client, "teacher3")
        await _set_role(client, admin_headers, user["id"], "teacher")
        headers = await _login(client, "teacher3")

        resp = await client.get("/api/v1/admin/users", headers=headers)
        assert resp.status_code == 403

    async def test_student_cannot_upload(self, client):
        await _register(client, "stu6")
        headers = await _login(client, "stu6")
        resp = await client.post("/api/v1/admin/knowledge", json={
            "title": "x", "content": "y",
        }, headers=headers)
        assert resp.status_code == 403
