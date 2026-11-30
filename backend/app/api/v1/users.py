"""
用户与角色管理 API（仅管理员）

三角色模型：
- admin   管理员：可改他人角色、可管理知识库
- teacher 教务人员：可管理知识库
- student 学生：只能问答

防呆规则：不能修改自己的角色。
管理员一键把自己降成学生后，就再也没人能改回来了 —— 只要"不能改自己"这条成立，
"系统至少留一名管理员"就自动成立（改别人时自己仍是管理员），因此不需要额外计数校验。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_admin_user
from app.core.database import get_db
from app.models.user import ROLE_LABELS, ROLES, User
from app.services import auth_service

router = APIRouter(prefix="/admin/users", tags=["用户管理"])


class UserItem(BaseModel):
    id: str
    username: str
    role: str
    role_label: str
    is_admin: bool
    created_at: str


class UpdateRoleRequest(BaseModel):
    role: str = Field(..., description="admin / teacher / student")


def _to_item(user: User) -> UserItem:
    return UserItem(
        id=user.id,
        username=user.username,
        role=user.role,
        role_label=ROLE_LABELS.get(user.role, user.role),
        is_admin=user.is_admin,
        created_at=user.created_at.isoformat() if user.created_at else "",
    )


@router.get("", response_model=list[UserItem])
async def list_users(
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """列出所有用户及其角色"""
    users = await auth_service.list_users(db)
    return [_to_item(u) for u in users]


@router.patch("/{user_id}/role", response_model=UserItem)
async def update_user_role(
    user_id: str,
    req: UpdateRoleRequest,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """修改用户角色"""
    if req.role not in ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"未知角色: {req.role}（可选：{', '.join(ROLES)}）",
        )

    target = await auth_service.get_user_by_id(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")

    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="不能修改自己的角色")

    await auth_service.set_user_role(db, target, req.role)
    return _to_item(target)
