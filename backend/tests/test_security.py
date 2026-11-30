"""
测试 app.core.security — JWT Token + 密码哈希
纯函数测试，无需数据库或外部服务
"""
import time
import pytest
from datetime import timedelta
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_token,
)


class TestPasswordHashing:
    """密码哈希和验证"""

    def test_hash_and_verify_correct_password(self):
        """正确密码应该验证通过"""
        password = "my_secure_password_123"
        hashed = hash_password(password)
        assert hashed != password
        assert verify_password(password, hashed) is True

    def test_verify_wrong_password(self):
        """错误密码应该验证失败"""
        hashed = hash_password("correct_password")
        assert verify_password("wrong_password", hashed) is False

    def test_hash_is_deterministic_for_verify(self):
        """同一个密码的哈希可以正确验证（每次哈希不同但都能验证）"""
        password = "test_password"
        hash1 = hash_password(password)
        hash2 = hash_password(password)
        # bcrypt 每次生成不同的盐，所以哈希值不同
        assert hash1 != hash2
        # 但两个都能验证
        assert verify_password(password, hash1) is True
        assert verify_password(password, hash2) is True

    def test_empty_password(self):
        """空密码也能正常哈希和验证"""
        hashed = hash_password("")
        assert verify_password("", hashed) is True
        assert verify_password("x", hashed) is False

    def test_unicode_password(self):
        """Unicode 密码（中文）"""
        password = "我的密码123！@#"
        hashed = hash_password(password)
        assert verify_password(password, hashed) is True


class TestAccessToken:
    """Access Token 创建和验证"""

    def test_create_and_decode(self):
        """创建 token 后能正常解码"""
        data = {"sub": "user-123", "username": "testuser", "is_admin": False}
        token = create_access_token(data)
        decoded = decode_token(token)
        assert decoded is not None
        assert decoded["sub"] == "user-123"
        assert decoded["username"] == "testuser"
        assert decoded["is_admin"] is False
        assert decoded["type"] == "access"
        assert "exp" in decoded

    def test_token_type_is_access(self):
        """Access Token 的 type 字段应为 'access'"""
        token = create_access_token({"sub": "u1"})
        decoded = decode_token(token)
        assert decoded["type"] == "access"

    def test_custom_expiry(self):
        """自定义过期时间"""
        data = {"sub": "u1"}
        token = create_access_token(data, expires_delta=timedelta(hours=1))
        decoded = decode_token(token)
        assert decoded is not None

    def test_expired_token(self):
        """过期 token 解码返回 None"""
        data = {"sub": "u1"}
        # 创建一个立即过期的 token
        token = create_access_token(data, expires_delta=timedelta(seconds=-1))
        decoded = decode_token(token)
        assert decoded is None

    def test_decode_invalid_token(self):
        """无效 token 解码返回 None"""
        assert decode_token("not.a.valid.token") is None
        assert decode_token("") is None
        assert decode_token("abc.def.ghi") is None

    def test_tampered_token(self):
        """
        被篡改的 token 解码返回 None

        注意：不能只改 base64 的最后一个字符 —— 43 字符编码 256 bit 签名时，
        末位有 2 个填充比特不起作用，改动后可能解码出完全相同的签名，
        导致断言随 jose 版本漂移。这里改签名中段，保证比特真正变化。
        """
        token = create_access_token({"sub": "u1"})
        header, payload, signature = token.split(".")
        mid = len(signature) // 2
        replacement = "A" if signature[mid] != "A" else "B"
        tampered_sig = signature[:mid] + replacement + signature[mid + 1:]
        tampered = f"{header}.{payload}.{tampered_sig}"

        assert decode_token(tampered) is None


class TestRefreshToken:
    """Refresh Token 创建和验证"""

    def test_create_and_decode(self):
        """刷新 token 能正常解码"""
        data = {"sub": "user-456", "username": "admin", "is_admin": True}
        token = create_refresh_token(data)
        decoded = decode_token(token)
        assert decoded is not None
        assert decoded["sub"] == "user-456"
        assert decoded["is_admin"] is True
        assert decoded["type"] == "refresh"

    def test_token_type_is_refresh(self):
        """Refresh Token 的 type 字段应为 'refresh'"""
        token = create_refresh_token({"sub": "u1"})
        decoded = decode_token(token)
        assert decoded["type"] == "refresh"

    def test_longer_expiry_than_access(self):
        """Refresh Token 过期时间应比 Access Token 长"""
        data = {"sub": "u1"}
        access = create_access_token(data)
        refresh = create_refresh_token(data)

        access_decoded = decode_token(access)
        refresh_decoded = decode_token(refresh)

        # refresh 的过期时间应该晚于 access
        assert refresh_decoded["exp"] > access_decoded["exp"]


class TestTokenEdgeCases:
    """边界情况"""

    def test_empty_data(self):
        """空字典 token"""
        token = create_access_token({})
        decoded = decode_token(token)
        assert decoded is not None
        assert decoded["type"] == "access"

    def test_special_characters_in_username(self):
        """用户名包含特殊字符"""
        data = {"sub": "user-001", "username": "test@user!中文"}
        token = create_access_token(data)
        decoded = decode_token(token)
        assert decoded["username"] == "test@user!中文"

    def test_very_long_user_id(self):
        """很长的 user ID"""
        data = {"sub": "u" * 500}
        token = create_access_token(data)
        decoded = decode_token(token)
        assert decoded["sub"] == "u" * 500
