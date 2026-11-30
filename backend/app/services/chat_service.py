"""
会话与消息服务
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.orm import selectinload
from app.models.session import Session
from app.models.message import Message


async def create_session(db: AsyncSession, user_id: str, title: str = "新会话") -> Session:
    """创建新会话"""
    session = Session(user_id=user_id, title=title)
    db.add(session)
    await db.flush()
    await db.refresh(session)
    return session


async def get_user_sessions(db: AsyncSession, user_id: str) -> list[Session]:
    """获取用户的所有会话（按更新时间倒序，加载消息数）"""
    result = await db.execute(
        select(Session)
        .where(Session.user_id == user_id)
        .options(selectinload(Session.messages))
        .order_by(desc(Session.updated_at), desc(Session.created_at))
    )
    return list(result.scalars().all())


async def get_session_messages(
    db: AsyncSession, session_id: str, user_id: str
) -> list[Message]:
    """获取会话消息（验证所属用户）"""
    # 验证会话属于该用户
    session_result = await db.execute(
        select(Session).where(Session.id == session_id, Session.user_id == user_id)
    )
    session = session_result.scalar_one_or_none()
    if not session:
        return []

    result = await db.execute(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(Message.created_at)
    )
    return list(result.scalars().all())


async def save_message(
    db: AsyncSession,
    session_id: str,
    role: str,
    content: str,
    citations: list | None = None,
) -> Message:
    """保存消息"""
    message = Message(
        session_id=session_id,
        role=role,
        content=content,
        citations=citations or [],
    )
    db.add(message)

    # 更新会话时间
    result = await db.execute(select(Session).where(Session.id == session_id))
    session = result.scalar_one_or_none()
    if session:
        from datetime import datetime, timezone
        session.updated_at = datetime.now(timezone.utc)

    await db.flush()
    await db.refresh(message)
    return message


async def session_belongs_to(db: AsyncSession, session_id: str, user_id: str) -> bool:
    """
    校验会话是否属于该用户

    写操作前必须调用。教务场景下会话里可能包含成绩、学籍等个人信息，
    缺少这个校验会导致任意登录用户向他人会话写入内容（越权）。
    """
    result = await db.execute(
        select(Session.id).where(Session.id == session_id, Session.user_id == user_id)
    )
    return result.scalar_one_or_none() is not None


async def delete_session(db: AsyncSession, session_id: str, user_id: str):
    """删除会话（仅限所属用户）"""
    result = await db.execute(
        select(Session).where(Session.id == session_id, Session.user_id == user_id)
    )
    session = result.scalar_one_or_none()
    if session:
        await db.delete(session)
        await db.flush()


async def rename_session(
    db: AsyncSession, session_id: str, user_id: str, new_title: str
) -> Session | None:
    """重命名会话"""
    result = await db.execute(
        select(Session).where(Session.id == session_id, Session.user_id == user_id)
    )
    session = result.scalar_one_or_none()
    if session:
        session.title = new_title
        await db.flush()
        await db.refresh(session)
    return session
