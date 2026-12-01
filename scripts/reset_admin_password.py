#!/usr/bin/env python
"""
重置（或创建）指定用户密码。

为什么需要单独一个脚本：
`create_admin_if_not_exists` 只在用户不存在时才创建，已存在的账号不会更新密码。
于是接手一个已有数据库时（或忘了自己上次设的密码），会出现「按配置启动却登不进去、
且无从查起」的情况 —— 密码是哈希存的，反查不出来，只能重置。

用法（在项目根目录执行）：
    python scripts/reset_admin_password.py --username admin --password 你的新密码
    python scripts/reset_admin_password.py --username admin --password 新密码 --role admin

注意：脚本会按 DATABASE_URL 连库，默认与后端一致（backend/campus_qa.db）。
若你通过环境变量改了库，请一并带上同样的环境变量。
"""
import argparse
import asyncio
import os
import sys

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
sys.path.insert(0, BACKEND_DIR)
# 数据库默认是相对路径（./campus_qa.db），必须切到 backend 才和后端指向同一个文件
os.chdir(BACKEND_DIR)

from sqlalchemy import select  # noqa: E402

from app.core.database import async_session, init_db  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models.user import User  # noqa: E402

ROLES = ("admin", "teacher", "student")


async def reset(username: str, password: str, role: str | None) -> int:
    await init_db()
    async with async_session() as db:
        user = (
            await db.execute(select(User).where(User.username == username))
        ).scalar_one_or_none()

        if user is None:
            user = User(
                username=username,
                password_hash=hash_password(password),
                role=role or "admin",
            )
            db.add(user)
            await db.commit()
            print(f"用户不存在，已创建：{username}（角色 {user.role}）")
            return 0

        user.password_hash = hash_password(password)
        if role:
            user.role = role
        await db.commit()
        print(f"已重置密码：{username}（角色 {user.role}）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="重置 / 创建用户密码")
    ap.add_argument("--username", default="admin", help="用户名，默认 admin")
    ap.add_argument("--password", required=True, help="新密码（明文，脚本内做哈希）")
    ap.add_argument("--role", choices=ROLES, help="同时指定角色（仅在创建新用户或需要调整时用）")
    args = ap.parse_args()

    if len(args.password) < 6:
        print("密码至少 6 位", file=sys.stderr)
        return 2

    return asyncio.run(reset(args.username, args.password, args.role))


if __name__ == "__main__":
    raise SystemExit(main())
