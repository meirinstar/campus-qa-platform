"""
认证 API：注册、登录、刷新 Token、修改密码
"""
from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.security import decode_token
from app.api.dependencies import get_current_user as current_user_dep
from app.models.user import ROLE_LABELS, User
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["认证"])


# --- 请求/响应模型 ---

class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=50, description="用户名")
    password: str = Field(..., min_length=6, max_length=100, description="密码")

class LoginRequest(BaseModel):
    username: str = Field(..., description="用户名")
    password: str = Field(..., description="密码")

class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., description="旧密码")
    new_password: str = Field(..., min_length=6, max_length=100, description="新密码")

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"

class UserResponse(BaseModel):
    id: str
    username: str
    role: str
    role_label: str
    is_admin: bool

    class Config:
        from_attributes = True


def _user_response(user) -> UserResponse:
    """统一的用户信息序列化（带角色中文名，前端直接展示）"""
    return UserResponse(
        id=user.id,
        username=user.username,
        role=user.role,
        role_label=ROLE_LABELS.get(user.role, user.role),
        is_admin=user.is_admin,
    )


# --- API 路由 ---

@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(req: RegisterRequest, db: AsyncSession = Depends(get_db)):
    """用户注册（默认学生角色）"""
    existing = await auth_service.get_user_by_username(db, req.username)
    if existing:
        raise HTTPException(status_code=409, detail="用户名已存在")
    user = await auth_service.register_user(db, req.username, req.password)
    return _user_response(user)


@router.get("/me", response_model=UserResponse)
async def me(user=Depends(current_user_dep)):
    """
    当前登录用户信息

    权限判断以数据库为准而不是 token 里的 role：
    管理员改了某人的角色后，对方不需要重新登录，下一次请求就生效。
    """
    return _user_response(user)


@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, db: AsyncSession = Depends(get_db)):
    """用户登录"""
    user = await auth_service.authenticate_user(db, req.username, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    return auth_service.generate_tokens(user)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(refresh_token: str, db: AsyncSession = Depends(get_db)):
    """刷新 Token"""
    payload = decode_token(refresh_token)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Token 无效或已过期")

    user = await auth_service.get_user_by_id(db, payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")

    return auth_service.generate_tokens(user)


@router.post("/change-password")
async def change_password(
    req: ChangePasswordRequest,
    authorization: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """修改密码（需要登录）"""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="请先登录")
    token = authorization.split(" ", 1)[1]
    payload = decode_token(token)
    if not payload or payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Token 无效或已过期")

    user = await auth_service.get_user_by_id(db, payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在")

    success = await auth_service.change_password(db, user, req.old_password, req.new_password)
    if not success:
        raise HTTPException(status_code=400, detail="原密码错误")

    return {"message": "密码修改成功"}
