"""
认证中间件依赖
从 Authorization header 提取并验证 JWT Token，并按角色鉴权

角色模型（三角色）：
- admin   管理员：用户角色管理 + 知识库管理
- teacher 教务人员：知识库管理（含上传/删除/重建索引）
- student 学生：只能问答与查看自己的会话

为什么不做成 require_roles(*roles) 工厂函数？
FastAPI 的依赖注入要求可调用对象稳定可识别，闭包工厂会让 OpenAPI 里的鉴权声明变糊，
而本项目只有三档权限，显式写三个依赖更直白、也更好测试。
"""
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.security import decode_token
from app.models.user import ROLE_ADMIN
from app.services.auth_service import get_user_by_id

security_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    db: AsyncSession = Depends(get_db),
):
    """从 JWT 中解析当前用户（任何登录用户可访问的接口用）"""
    if not credentials:
        raise HTTPException(status_code=401, detail="请先登录")
    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Token 无效或已过期，请重新登录")
    user = await get_user_by_id(db, payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")
    return user


async def get_admin_user(
    user=Depends(get_current_user),
):
    """仅管理员（用户管理、提权等敏感操作）"""
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="仅管理员可访问")
    return user


async def get_staff_user(
    user=Depends(get_current_user),
):
    """管理员或教务人员（知识库维护类接口）"""
    if not user.can_manage_knowledge:
        raise HTTPException(
            status_code=403,
            detail="需要管理员或教务人员权限",
        )
    return user
