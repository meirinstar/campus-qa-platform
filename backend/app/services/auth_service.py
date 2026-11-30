"""
认证服务：用户注册、登录、密码修改
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.user import User, ROLE_ADMIN, ROLE_STUDENT, ROLES
from app.core.security import hash_password, verify_password, create_access_token, create_refresh_token


async def get_user_by_username(db: AsyncSession, username: str) -> User | None:
    """根据用户名查用户"""
    result = await db.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: str) -> User | None:
    """根据 ID 查用户"""
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def register_user(db: AsyncSession, username: str, password: str) -> User:
    """注册新用户（一律为学生角色，提权只能由管理员操作）"""
    user = User(
        username=username,
        password_hash=hash_password(password),
        role=ROLE_STUDENT,
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, username: str, password: str) -> User | None:
    """验证用户名密码，成功返回 User，失败返回 None"""
    user = await get_user_by_username(db, username)
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def generate_tokens(user: User) -> dict:
    """为用户生成 access + refresh token 对"""
    token_data = {
        "sub": user.id,
        "username": user.username,
        "role": user.role,
        # 保留 is_admin 字段：旧前端与旧测试仍读它
        "is_admin": user.is_admin,
    }
    return {
        "access_token": create_access_token(token_data),
        "refresh_token": create_refresh_token(token_data),
        "token_type": "bearer",
    }


async def change_password(db: AsyncSession, user: User, old_password: str, new_password: str) -> bool:
    """修改密码，先验证旧密码"""
    if not verify_password(old_password, user.password_hash):
        return False
    user.password_hash = hash_password(new_password)
    await db.flush()
    return True


async def create_admin_if_not_exists(db: AsyncSession, username: str, password: str):
    """首次启动时检查并创建管理员"""
    admin = await get_user_by_username(db, username)
    if not admin:
        admin = User(
            username=username,
            password_hash=hash_password(password),
            role=ROLE_ADMIN,
        )
        db.add(admin)
        await db.flush()
        return admin

    # 老库升级：is_admin=1 但 role 没回填成功的，这里兜底提权
    if admin.role != ROLE_ADMIN:
        admin.role = ROLE_ADMIN
        await db.flush()
    return admin


async def list_users(db: AsyncSession) -> list[User]:
    """列出所有用户（管理员用）"""
    result = await db.execute(select(User).order_by(User.created_at.asc()))
    return list(result.scalars().all())


async def set_user_role(db: AsyncSession, user: User, role: str) -> User:
    """修改用户角色（管理员用）"""
    if role not in ROLES:
        raise ValueError(f"未知角色: {role}")
    user.role = role
    await db.flush()
    return user
