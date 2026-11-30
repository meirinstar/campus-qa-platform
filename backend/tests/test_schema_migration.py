"""
老库升级测试

场景：P0 之前的数据库只有 users.is_admin，没有 role 列；
直接换成新模型会在查询时炸 "no such column: users.role"。
init_db() 里的最小迁移表负责 ALTER + 回填，这里验证它真的能跑通。
"""
import sqlite3

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

import app.core.database as db_module


@pytest.fixture
def legacy_db(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE users (
            id VARCHAR(36) PRIMARY KEY,
            username VARCHAR(50) UNIQUE NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            is_admin BOOLEAN,
            created_at DATETIME
        )
        """
    )
    conn.execute(
        "INSERT INTO users VALUES ('u1', 'admin', 'hash', 1, '2024-01-01 00:00:00')"
    )
    conn.execute(
        "INSERT INTO users VALUES ('u2', 'student', 'hash', 0, '2024-01-01 00:00:00')"
    )
    conn.commit()
    conn.close()
    return path


async def test_ensure_schema_adds_role_and_backfills(legacy_db, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{legacy_db}")
    monkeypatch.setattr(db_module, "engine", engine)

    await db_module._ensure_schema()
    await engine.dispose()

    conn = sqlite3.connect(legacy_db)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    assert "role" in columns

    roles = dict(conn.execute("SELECT username, role FROM users").fetchall())
    assert roles["admin"] == "admin"  # 旧的 is_admin=1 被映射成管理员
    assert roles["student"] == "student"
    conn.close()


async def test_ensure_schema_is_idempotent(legacy_db, monkeypatch):
    """重复执行不会因为列已存在而报错"""
    engine = create_async_engine(f"sqlite+aiosqlite:///{legacy_db}")
    monkeypatch.setattr(db_module, "engine", engine)

    await db_module._ensure_schema()
    await db_module._ensure_schema()
    await engine.dispose()
