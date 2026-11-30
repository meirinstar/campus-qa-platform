"""知识库文档表"""
import uuid
from datetime import datetime
from sqlalchemy import String, Text, Integer, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


# 文档类型 —— 影响检索时的元数据过滤，也用于前端分类展示
DOC_TYPE_REGULATION = "regulation"  # 规章制度（学籍、考试、学位……）
DOC_TYPE_PROGRAM = "program"        # 培养方案 / 课程大纲
DOC_TYPE_NOTICE = "notice"          # 通知公告
DOC_TYPE_FAQ = "faq"                # 常见问题

DOC_TYPES = (DOC_TYPE_REGULATION, DOC_TYPE_PROGRAM, DOC_TYPE_NOTICE, DOC_TYPE_FAQ)
DOC_TYPE_LABELS = {
    DOC_TYPE_REGULATION: "规章制度",
    DOC_TYPE_PROGRAM: "培养方案",
    DOC_TYPE_NOTICE: "通知公告",
    DOC_TYPE_FAQ: "常见问题",
}

# 索引状态 —— 异步索引时前端需要轮询这两个字段
STATUS_PENDING = "pending"      # 已入库，等待 worker 索引
STATUS_INDEXING = "indexing"    # worker 正在索引
STATUS_READY = "ready"          # 索引完成，可被检索
STATUS_FAILED = "failed"        # 索引失败，error_msg 给出原因


class KnowledgeDoc(Base):
    __tablename__ = "knowledge_docs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    file_type: Mapped[str] = mapped_column(
        String(20), default="manual"
    )
    # 教务属性：检索时按类型/年级过滤
    doc_type: Mapped[str] = mapped_column(
        String(20), default=DOC_TYPE_REGULATION, nullable=False
    )
    grade_years: Mapped[str] = mapped_column(
        String(200), default="all", nullable=False
    )  # "all" 或 "2023,2024" 这样的逗号分隔
    # 索引状态（同步索引时直接 ready；异步索引时 pending → indexing → ready/failed）
    status: Mapped[str] = mapped_column(
        String(20), default=STATUS_READY, nullable=False
    )
    error_msg: Mapped[str | None] = mapped_column(String(500), nullable=True)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 来源元数据（文件名 / 页数 / 原格式）以 JSON 保存，
    # 这样重建索引（改文档、异步重跑）时不会丢失引用所需的来源信息
    source_meta: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
