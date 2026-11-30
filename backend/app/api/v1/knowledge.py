"""
知识库管理 API

权限：管理员（admin）与教务人员（teacher）均可用；
      区别在于角色管理接口只对 admin 开放（见 api/v1/users.py）。
"""
import json
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_staff_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models.knowledge import (
    DOC_TYPES,
    DOC_TYPE_LABELS,
    DOC_TYPE_REGULATION,
    STATUS_PENDING,
    KnowledgeDoc,
)
from app.models.user import User
from app.services import knowledge_service
from app.services.document_parser import get_supported_extensions, parse_document

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/admin/knowledge", tags=["知识库管理"])


def _validate_doc_type(doc_type: str) -> str:
    if doc_type not in DOC_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"未知文档类型: {doc_type}（可选：{', '.join(DOC_TYPES)}）",
        )
    return doc_type


class CreateDocRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    content: str = Field(..., min_length=1)
    doc_type: str = Field(DOC_TYPE_REGULATION, description="regulation/program/notice/faq")
    grade_years: str = Field("all", description="all 或 2023,2024")


class UpdateDocRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    content: str = Field(..., min_length=1)
    doc_type: str | None = None
    grade_years: str | None = None


class DocResponse(BaseModel):
    id: str
    title: str
    content_preview: str
    chunk_count: int
    file_type: str
    doc_type: str
    grade_years: str
    status: str
    error_msg: str | None = None
    created_at: str

    class Config:
        from_attributes = True


def _to_response(doc: KnowledgeDoc, preview_chars: int = 200) -> DocResponse:
    content = doc.content or ""
    preview = content[:preview_chars] + "..." if len(content) > preview_chars else content
    return DocResponse(
        id=doc.id,
        title=doc.title,
        content_preview=preview,
        chunk_count=doc.chunk_count,
        file_type=doc.file_type,
        doc_type=doc.doc_type,
        grade_years=doc.grade_years,
        status=doc.status,
        error_msg=doc.error_msg,
        created_at=doc.created_at.isoformat() if doc.created_at else "",
    )


@router.get("", response_model=list[DocResponse])
async def list_docs(
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """列出所有知识库文档（含索引状态，前端可据此轮询 pending 文档）"""
    docs = await knowledge_service.get_all_docs(db)
    return [_to_response(d) for d in docs]


@router.get("/formats")
async def supported_formats(staff: User = Depends(get_staff_user)):
    """查询支持的文件格式"""
    return {
        "formats": [
            {"extension": ext, "description": _format_description(ext)}
            for ext in get_supported_extensions()
        ],
        # 前端下拉框用：文档类型与中文名
        "doc_types": [
            {"value": value, "label": DOC_TYPE_LABELS[value]} for value in DOC_TYPES
        ],
    }


def _format_description(ext: str) -> str:
    """扩展名 → 人类可读描述"""
    mapping = {
        ".pdf": "PDF 文档",
        ".docx": "Word 文档 (.docx)",
        ".md": "Markdown 文档",
        ".markdown": "Markdown 文档",
        ".txt": "纯文本文件",
        ".text": "纯文本文件",
        ".log": "日志文件",
        ".csv": "CSV 文件",
    }
    return mapping.get(ext, f"{ext} 文件")


@router.get("/search")
async def search_docs(
    q: str,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """搜索知识库文档（按标题）"""
    docs = await knowledge_service.search_docs(db, q)
    return [
        {
            "id": d.id,
            "title": d.title,
            "content_preview": d.content[:200] + "..." if len(d.content) > 200 else d.content,
            "chunk_count": d.chunk_count,
            "doc_type": d.doc_type,
            "status": d.status,
            "created_at": d.created_at.isoformat(),
        }
        for d in docs
    ]


@router.get("/{doc_id}", response_model=DocResponse)
async def get_doc(
    doc_id: str,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """获取单个知识库文档详情"""
    doc = await knowledge_service.get_doc_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    return _to_response(doc, preview_chars=len(doc.content or ""))


@router.post("", response_model=DocResponse, status_code=201)
async def create_doc(
    req: CreateDocRequest,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """手动创建知识库文档（分块 + 向量化索引）"""
    doc = await knowledge_service.create_knowledge(
        db,
        req.title,
        req.content,
        "manual",
        doc_type=_validate_doc_type(req.doc_type),
        grade_years=req.grade_years,
    )
    return _to_response(doc)


@router.put("/{doc_id}", response_model=DocResponse)
async def update_doc(
    doc_id: str,
    req: UpdateDocRequest,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """修改知识库文档（自动重建向量索引）"""
    doc = await knowledge_service.update_knowledge(
        db,
        doc_id,
        req.title,
        req.content,
        doc_type=_validate_doc_type(req.doc_type) if req.doc_type else None,
        grade_years=req.grade_years,
    )
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    return _to_response(doc)


@router.post("/{doc_id}/reindex")
async def reindex_doc(
    doc_id: str,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """
    重建单个文档索引

    异步索引开启时投递给 Celery（立即返回 pending），否则同步执行。
    也是"索引失败后重试"的入口。
    """
    doc = await knowledge_service.get_doc_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")

    if knowledge_service.settings.async_index_enabled:
        doc.status = STATUS_PENDING
        doc.error_msg = None
        await db.commit()
        if knowledge_service.enqueue_index(doc.id):
            return {"message": "已提交后台索引", "status": doc.status}

    try:
        await knowledge_service.reindex_document(db, doc)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"索引失败: {exc}")
    return {"message": "索引完成", "status": doc.status, "chunk_count": doc.chunk_count}


@router.delete("/{doc_id}")
async def delete_doc(
    doc_id: str,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """删除知识库文档（同时清理向量数据）"""
    await knowledge_service.delete_knowledge(db, doc_id)
    return {"message": "文档已删除"}


@router.post("/import")
async def import_docs(
    file: UploadFile = File(...),
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """批量导入 JSON 文件（支持每条记录带 doc_type / grade_years）"""
    if not file.filename.endswith(".json"):
        raise HTTPException(status_code=400, detail="仅支持 JSON 格式文件")
    content = await file.read()
    data = json.loads(content)
    count = await knowledge_service.import_json(db, data)
    return {"message": f"成功导入 {count} 条文档"}


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    doc_type: str = Form(DOC_TYPE_REGULATION),
    grade_years: str = Form("all"),
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """
    上传文档自动解析入库

    支持格式：PDF (.pdf) / Word (.docx) / Markdown (.md) / 纯文本 (.txt)
    流程：校验 → 解析 → 清洗 → 入库（分块 + 索引）

    索引策略：
    - async_index_enabled=True 且 broker 可用 → 立即返回，status=pending，后台索引
    - 否则 → 同步索引，接口耗时为"解析 + 向量化"的总时长
    """
    # 1. 校验文件
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    _validate_doc_type(doc_type)

    # 限制文件大小（10MB）
    content = await file.read()
    max_size = 10 * 1024 * 1024
    if len(content) > max_size:
        raise HTTPException(
            status_code=400,
            detail=f"文件过大（{len(content) / 1024 / 1024:.1f}MB），最大支持 10MB",
        )

    # 2. 解析文档
    try:
        parsed = parse_document(content, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"缺少解析依赖: {e}")
    except Exception as e:
        logger.error(f"文档解析失败 [{file.filename}]: {e}")
        raise HTTPException(status_code=500, detail=f"文档解析失败: {e}")

    # 3. 入库（分块 + 向量化 + 索引，携带来源 metadata）
    try:
        doc = await knowledge_service.create_knowledge(
            db,
            title=parsed.title,
            content=parsed.content,
            file_type=parsed.metadata.get(
                "format",
                file.filename.rsplit(".", 1)[-1] if "." in file.filename else "unknown",
            ),
            source_metadata=parsed.metadata,  # 文件名/页数等，重建索引时仍保留
            doc_type=doc_type,
            grade_years=grade_years,
        )
    except Exception as e:
        logger.error(f"知识入库失败 [{file.filename}]: {e}")
        raise HTTPException(status_code=500, detail=f"知识入库失败: {e}")

    return {
        "message": "上传成功，索引中" if doc.status == STATUS_PENDING else "上传成功",
        "doc": {
            "id": doc.id,
            "title": doc.title,
            "chunk_count": doc.chunk_count,
            "file_type": doc.file_type,
            "doc_type": doc.doc_type,
            "grade_years": doc.grade_years,
            "status": doc.status,
            "metadata": parsed.metadata,
            "content_preview": parsed.content[:200] + "..." if len(parsed.content) > 200 else parsed.content,
        },
    }
