"""
认证 API 集成测试 — 覆盖 /api/v1/auth/* 全部端点

测试从 HTTP 请求到数据库的完整链路：
注册 → 登录 → Token 刷新 → 改密码 → 异常处理
"""
import pytest


class TestRegister:
    """POST /auth/register — 用户注册"""

    async def test_register_success(self, client):
        """正常注册返回 201 + 用户信息"""
        resp = await client.post("/api/v1/auth/register", json={
            "username": "newuser",
            "password": "password123",
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["username"] == "newuser"
        assert data["is_admin"] is False
        assert "id" in data

    async def test_register_duplicate_username(self, client):
        """重复用户名返回 409"""
        await client.post("/api/v1/auth/register", json={
            "username": "dupuser",
            "password": "pass123456",
        })
        resp = await client.post("/api/v1/auth/register", json={
            "username": "dupuser",
            "password": "another456",
        })
        assert resp.status_code == 409
        assert "已存在" in resp.json()["detail"]

    async def test_register_short_username(self, client):
        """用户名过短返回 422（Pydantic 校验）"""
        resp = await client.post("/api/v1/auth/register", json={
            "username": "a",
            "password": "validpassword",
        })
        assert resp.status_code == 422

    async def test_register_short_password(self, client):
        """密码过短返回 422"""
        resp = await client.post("/api/v1/auth/register", json={
            "username": "validuser",
            "password": "12345",  # < 6
        })
        assert resp.status_code == 422

    async def test_register_missing_fields(self, client):
        """缺少必填字段返回 422"""
        resp = await client.post("/api/v1/auth/register", json={
            "username": "test",
        })
        assert resp.status_code == 422


class TestLogin:
    """POST /auth/login — 用户登录"""

    @pytest.fixture
    async def registered_user(self, client):
        """预先注册一个用户"""
        await client.post("/api/v1/auth/register", json={
            "username": "loginuser",
            "password": "loginpass123",
        })

    async def test_login_success(self, client, registered_user):
        """正常登录返回 token 对"""
        resp = await client.post("/api/v1/auth/login", json={
            "username": "loginuser",
            "password": "loginpass123",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"
        # access_token 应该是有效的 JWT（3段 base64）
        assert data["access_token"].count('.') == 2
        assert data["refresh_token"].count('.') == 2

    async def test_login_wrong_password(self, client, registered_user):
        """密码错误返回 401"""
        resp = await client.post("/api/v1/auth/login", json={
            "username": "loginuser",
            "password": "wrongpassword",
        })
        assert resp.status_code == 401
        assert "错误" in resp.json()["detail"]

    async def test_login_nonexistent_user(self, client):
        """不存在的用户返回 401"""
        resp = await client.post("/api/v1/auth/login", json={
            "username": "nobody",
            "password": "whatever",
        })
        assert resp.status_code == 401


class TestAdminLogin:
    """管理员登录"""

    async def test_admin_login(self, client):
        """管理员账号应能正常登录（lifespan 自动创建）"""
        resp = await client.post("/api/v1/auth/login", json={
            "username": "admin",
            "password": "admin123",
        })
        assert resp.status_code == 200
        # 从 token 中解析 is_admin
        import base64, json
        token = resp.json()["access_token"]
        payload = token.split('.')[1]
        # 补齐 padding
        payload += '=' * (4 - len(payload) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(payload))
        assert decoded["is_admin"] is True


class TestRefreshToken:
    """POST /auth/refresh — Token 刷新"""

    async def test_refresh_success(self, client):
        """使用有效 refresh_token 获取新 token 对"""
        # 注册 + 登录
        await client.post("/api/v1/auth/register", json={
            "username": "refreshuser",
            "password": "refresh123",
        })
        login_resp = await client.post("/api/v1/auth/login", json={
            "username": "refreshuser",
            "password": "refresh123",
        })
        refresh_token = login_resp.json()["refresh_token"]

        # 刷新
        resp = await client.post(
            "/api/v1/auth/refresh",
            params={"refresh_token": refresh_token},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["access_token"] != login_resp.json()["access_token"]  # 新 token 应不同

    async def test_refresh_with_access_token_fails(self, client):
        """用 access_token 刷新应该失败"""
        await client.post("/api/v1/auth/register", json={
            "username": "failuser",
            "password": "fail123456",
        })
        login_resp = await client.post("/api/v1/auth/login", json={
            "username": "failuser",
            "password": "fail123456",
        })
        access_token = login_resp.json()["access_token"]

        resp = await client.post(
            "/api/v1/auth/refresh",
            params={"refresh_token": access_token},
        )
        assert resp.status_code == 401  # type 不是 refresh

    async def test_refresh_invalid_token_fails(self, client):
        """伪造 token 返回 401"""
        resp = await client.post(
            "/api/v1/auth/refresh",
            params={"refresh_token": "not.a.real.token"},
        )
        assert resp.status_code == 401


class TestChangePassword:
    """POST /auth/change-password — 修改密码"""

    async def test_change_password_success(self, client, auth_headers):
        """正常修改密码"""
        resp = await client.post(
            "/api/v1/auth/change-password",
            json={"old_password": "testpass123", "new_password": "newpass456"},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["message"] == "密码修改成功"

    async def test_login_with_new_password(self, client, auth_headers):
        """修改密码后能用新密码登录"""
        # 改密码
        await client.post(
            "/api/v1/auth/change-password",
            json={"old_password": "testpass123", "new_password": "brandnew789"},
            headers=auth_headers,
        )
        # 用新密码登录
        resp = await client.post("/api/v1/auth/login", json={
            "username": "testuser",
            "password": "brandnew789",
        })
        assert resp.status_code == 200

    async def test_login_with_old_password_fails(self, client, auth_headers):
        """修改密码后旧密码无法登录"""
        await client.post(
            "/api/v1/auth/change-password",
            json={"old_password": "testpass123", "new_password": "another789"},
            headers=auth_headers,
        )
        resp = await client.post("/api/v1/auth/login", json={
            "username": "testuser",
            "password": "testpass123",
        })
        assert resp.status_code == 401

    async def test_change_password_wrong_old(self, client, auth_headers):
        """旧密码错误返回 400"""
        resp = await client.post(
            "/api/v1/auth/change-password",
            json={"old_password": "wrongpassword", "new_password": "newpass456"},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert "原密码错误" in resp.json()["detail"]

    async def test_change_password_without_auth(self, client):
        """未登录修改密码返回 401"""
        resp = await client.post(
            "/api/v1/auth/change-password",
            json={"old_password": "old", "new_password": "new123456"},
        )
        assert resp.status_code == 401


class TestAuthEdgeCases:
    """认证边界场景"""

    async def test_unauthorized_access(self, client):
        """未登录访问受保护接口返回 401"""
        resp = await client.get("/api/v1/sessions")
        assert resp.status_code == 401

    async def test_invalid_token_format(self, client):
        """格式错误的 token 返回 401"""
        resp = await client.get(
            "/api/v1/sessions",
            headers={"Authorization": "Bearer invalid-token-format"},
        )
        assert resp.status_code == 401

    async def test_malformed_json(self, client):
        """畸形 JSON 请求体返回 422"""
        resp = await client.post(
            "/api/v1/auth/login",
            content="not valid json",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 422

    async def test_health_check_no_auth(self, client):
        """健康检查不需要认证"""
        resp = await client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
