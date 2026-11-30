"""
用户会话管理 API
"""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.api.dependencies import get_current_user
from app.models.user import User
from app.services import chat_service

router = APIRouter(prefix="/sessions", tags=["会话管理"])


class CreateSessionRequest(BaseModel):
    title: str = Field(default="新会话", max_length=200)

class RenameSessionRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)

class SessionResponse(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0

    class Config:
        from_attributes = True


@router.post("", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
async def create_session(
    req: CreateSessionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """创建新会话"""
    session = await chat_service.create_session(db, user.id, req.title)
    return SessionResponse(
        id=session.id,
        title=session.title,
        created_at=session.created_at.isoformat(),
        updated_at=session.updated_at.isoformat(),
        message_count=0,
    )


@router.get("", response_model=list[SessionResponse])
async def list_sessions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取当前用户的所有会话（按更新时间倒序）"""
    sessions = await chat_service.get_user_sessions(db, user.id)
    return [
        SessionResponse(
            id=s.id,
            title=s.title,
            created_at=s.created_at.isoformat(),
            updated_at=s.updated_at.isoformat(),
            message_count=len(s.messages) if s.messages else 0,
        )
        for s in sessions
    ]


@router.get("/{session_id}/messages")
async def get_session_messages(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取会话的所有消息"""
    messages = await chat_service.get_session_messages(db, session_id, user.id)
    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "citations": m.citations or [],
            "created_at": m.created_at.isoformat(),
        }
        for m in messages
    ]


@router.delete("/{session_id}")
async def delete_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """删除会话"""
    await chat_service.delete_session(db, session_id, user.id)
    return {"message": "会话已删除"}


@router.patch("/{session_id}")
async def rename_session(
    session_id: str,
    req: RenameSessionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """重命名会话"""
    session = await chat_service.rename_session(db, session_id, user.id, req.title)
    return {"message": "重命名成功", "title": session.title}
