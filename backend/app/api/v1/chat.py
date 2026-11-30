"""
RAG 问答 API（SSE 流式）
"""
import json
import asyncio
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.api.dependencies import get_current_user
from app.models.user import User
from app.services import chat_service

router = APIRouter(prefix="/chat", tags=["教务问答"])


def _sse(payload: dict) -> str:
    """统一 SSE 数据帧格式"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    # 可选检索过滤（前端高级筛选 / 教务按年级限定范围时使用）
    doc_type: str | None = Field(
        None, description="限定资料类型：regulation/program/notice/faq"
    )
    grade: str | None = Field(
        None, description="学生年级（如 2023），用于过滤适用年级不含该年级的资料"
    )


def build_filters(doc_type: str | None, grade: str | None) -> dict | None:
    """把请求参数组装成检索过滤器；都没传则返回 None（不过滤）"""
    filters: dict = {}
    if doc_type:
        filters["doc_type"] = doc_type
    if grade:
        filters["grade"] = grade
    return filters or None


@router.post("/{session_id}")
async def chat(
    session_id: str,
    req: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """向会话发送问题，流式返回 AI 回答"""

    # 会话归属校验：防止向他人会话写入消息（越权）
    if not await chat_service.session_belongs_to(db, session_id, user.id):
        raise HTTPException(status_code=404, detail="会话不存在")

    # 保存用户消息
    await chat_service.save_message(db, session_id, "user", req.question)

    # 获取历史消息作为上下文
    history_msgs = await chat_service.get_session_messages(db, session_id, user.id)

    # 构建 chat_history（取最近 10 轮对话）
    chat_history = [
        {"role": m.role, "content": m.content}
        for m in history_msgs[-20:]  # 最近 20 条消息 = 10 轮
    ]

    async def event_stream():
        full_answer = ""
        citations = []

        try:
            # 尝试导入 RAG 模块（可能在首次使用时才初始化）
            from app.rag.graph import run_rag

            async for chunk in run_rag(
                req.question,
                chat_history[:-1],  # 排除刚保存的消息
                filters=build_filters(req.doc_type, req.grade),
                user_id=user.id,   # 个人数据类问题需要知道"我是谁"
            ):
                if not isinstance(chunk, dict):
                    continue

                ctype = chunk.get("type")

                if ctype == "token":
                    full_answer += chunk.get("content", "")
                    yield _sse({"type": "token", "content": chunk["content"]})

                elif ctype == "citation":
                    citations = chunk.get("data", [])
                    yield _sse({"type": "citation", "data": citations})

                elif ctype == "reset":
                    # 引用校验失败：丢弃已输出正文，后续会重新下发拒答文案
                    full_answer = ""
                    citations = []
                    yield _sse({"type": "reset"})

                elif ctype == "notice":
                    yield _sse(
                        {
                            "type": "notice",
                            "level": chunk.get("level", "info"),
                            "message": chunk.get("message", ""),
                        }
                    )

        except ImportError:
            # RAG 模块未就绪时的回退
            fallback = "系统正在初始化知识库，请稍后再试。"
            for char in fallback:
                yield _sse({"type": "token", "content": char})
                await asyncio.sleep(0.02)
            full_answer = fallback

        # 保存 AI 回答
        await chat_service.save_message(
            db, session_id, "assistant", full_answer, citations
        )

        # 如果是第一条消息，更新会话标题
        if len(history_msgs) <= 1:
            await chat_service.rename_session(
                db, session_id, user.id, req.question[:30]
            )

        yield _sse({"type": "done"})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{session_id}/messages")
async def get_messages(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取会话历史消息"""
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
