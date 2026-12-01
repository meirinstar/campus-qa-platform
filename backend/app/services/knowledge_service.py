"""
知识库服务

索引流程统一收敛到 index_document()：
- 同步路径：API 请求内直接调用（无需 Redis，开发环境默认）
- 异步路径：Celery worker 内调用（上传接口立即返回，避免大 PDF 堵住请求）
两条路径共用同一份分块与写入逻辑，避免"同步有条款元数据、异步没有"这类偏差。
"""
import json
import logging
import re
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.knowledge import (
    KnowledgeDoc,
    DOC_TYPE_REGULATION,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_READY,
)
from app.rag.embeddings import get_embedding_service
from app.rag.retriever import retriever
from app.core.config import get_settings

embedding_service = get_embedding_service()
settings = get_settings()
logger = logging.getLogger(__name__)


async def get_all_docs(db: AsyncSession) -> list[KnowledgeDoc]:
    """获取所有知识库文档"""
    result = await db.execute(
        select(KnowledgeDoc).order_by(KnowledgeDoc.created_at.desc())
    )
    return list(result.scalars().all())


async def get_doc_by_id(db: AsyncSession, doc_id: str) -> KnowledgeDoc | None:
    """根据 ID 获取文档"""
    result = await db.execute(select(KnowledgeDoc).where(KnowledgeDoc.id == doc_id))
    return result.scalar_one_or_none()


def _load_source_meta(doc: KnowledgeDoc) -> dict:
    """读取文档的来源元数据（JSON），损坏时降级为空"""
    if not doc.source_meta:
        return {}
    try:
        data = json.loads(doc.source_meta)
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _build_chunk_metadata(doc: KnowledgeDoc) -> dict:
    """分块时写入向量库的元数据：来源信息 + 教务属性"""
    return {
        **_load_source_meta(doc),
        "format": doc.file_type,
        "doc_type": doc.doc_type or DOC_TYPE_REGULATION,
        "grade_years": doc.grade_years or "all",
    }


async def index_document(db: AsyncSession, doc: KnowledgeDoc) -> int:
    """
    为单个文档（重新）建索引：分块 → 向量化 → 写入 → 更新状态

    同步与异步两条路径共用；调用方负责 commit。
    """
    chunks, chunk_metadatas = split_text_with_metadata(
        doc.content,
        doc_id=doc.id,
        title=doc.title,
        source_metadata=_build_chunk_metadata(doc),
    )

    # 先清旧向量：重复索引不会产生孤儿分块
    retriever.delete_documents(doc.id)

    if chunks:
        embeddings = embedding_service.embed_texts(chunks)
        retriever.add_documents(doc.id, chunks, embeddings, chunk_metadatas)

    doc.chunk_count = len(chunks)
    doc.status = STATUS_READY
    doc.error_msg = None
    doc.indexed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await db.flush()
    return len(chunks)


def enqueue_index(doc_id: str) -> bool:
    """
    尝试把索引任务投递给 Celery，返回是否投递成功

    注意：异步索引是"可选加速"，不是必要条件 —— Redis/worker 不可用时
    必须静默退回同步索引，否则整个上传功能会被基础设施拖死。
    """
    if not settings.async_index_enabled:
        return False
    try:
        from tasks.index_task import index_single_document

        index_single_document.delay(doc_id)
        return True
    except Exception as exc:
        logger.warning(f"投递异步索引任务失败，退回同步索引: {exc}")
        return False


async def create_knowledge(
    db: AsyncSession,
    title: str,
    content: str,
    file_type: str = "manual",
    source_metadata: dict = None,
    doc_type: str = DOC_TYPE_REGULATION,
    grade_years: str = "all",
) -> KnowledgeDoc:
    """
    创建知识库文档并索引

    Args:
        title: 文档标题
        content: 文档文本内容
        file_type: 文件类型 (manual/json/pdf/docx/md/txt)
        source_metadata: 来源元数据 {
            "source": "原始文件名",
            "format": "pdf",
            "total_pages": 10,  # PDF 专用
            ...
        }
        doc_type: regulation / program / notice / faq
        grade_years: "all" 或 "2023,2024"
    """
    doc = KnowledgeDoc(
        title=title,
        content=content,
        file_type=file_type,
        doc_type=doc_type,
        grade_years=grade_years,
        status=STATUS_PENDING if settings.async_index_enabled else STATUS_READY,
        source_meta=json.dumps(source_metadata, ensure_ascii=False) if source_metadata else None,
    )
    db.add(doc)
    await db.flush()

    if settings.async_index_enabled:
        # worker 是另一个进程，必须让它看到已提交的记录，否则会"查不到文档"
        await db.commit()
        if enqueue_index(doc.id):
            await db.refresh(doc)
            return doc
        logger.warning("异步索引不可用，退回同步索引")

    await index_document(db, doc)
    await db.flush()
    await db.refresh(doc)
    return doc


async def reindex_document(db: AsyncSession, doc: KnowledgeDoc) -> KnowledgeDoc:
    """重建单个文档的索引（管理端"重建索引"按钮 / 失败重试）"""
    try:
        await index_document(db, doc)
    except Exception as exc:
        doc.status = STATUS_FAILED
        doc.error_msg = str(exc)[:490]
        await db.flush()
        raise
    await db.refresh(doc)
    return doc


async def delete_knowledge(db: AsyncSession, doc_id: str):
    """删除知识库文档"""
    doc = await get_doc_by_id(db, doc_id)
    if doc:
        # 从向量库删除
        retriever.delete_documents(doc_id)
        # 从数据库删除
        await db.delete(doc)
        await db.flush()


async def update_knowledge(
    db: AsyncSession,
    doc_id: str,
    title: str,
    content: str,
    doc_type: str | None = None,
    grade_years: str | None = None,
) -> KnowledgeDoc | None:
    """
    更新知识库文档并重建索引

    流程：更新字段 → 重新分块 → 删除旧向量 → 写入新向量
    """
    doc = await get_doc_by_id(db, doc_id)
    if not doc:
        return None

    doc.title = title
    doc.content = content
    if doc_type:
        doc.doc_type = doc_type
    if grade_years:
        doc.grade_years = grade_years

    await db.flush()
    await index_document(db, doc)
    await db.refresh(doc)
    return doc


async def import_json(db: AsyncSession, data: list[dict]) -> int:
    """批量导入 JSON 数据"""
    count = 0
    for item in data:
        title = item.get("title", item.get("name", "未命名文档"))
        content = item.get("content", json.dumps(item, ensure_ascii=False))
        await create_knowledge(
            db,
            title,
            content,
            "json",
            doc_type=item.get("doc_type", DOC_TYPE_REGULATION),
            grade_years=item.get("grade_years", "all"),
        )
        count += 1
    return count


async def search_docs(db: AsyncSession, keyword: str) -> list[KnowledgeDoc]:
    """按标题搜索文档"""
    result = await db.execute(
        select(KnowledgeDoc)
        .where(KnowledgeDoc.title.ilike(f"%{keyword}%"))
        .order_by(KnowledgeDoc.created_at.desc())
    )
    return list(result.scalars().all())


# ============================================================
# LangChain TextSplitter — 替代自定义 split_text
# ============================================================

def _get_text_splitter() -> "RecursiveCharacterTextSplitter":
    """
    获取 LangChain RecursiveCharacterTextSplitter 实例

    为什么用 RecursiveCharacterTextSplitter？
    - 按优先级尝试分隔符：\n\n → \n → 。 → . → 空格 → 字符
    - 对中文友好：识别句号作为自然断点
    - 保留语义完整性：不会在句子中间断开
    """
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    return RecursiveCharacterTextSplitter(
        separators=[
            "\n\n",    # 段落分隔（最高优先级）
            "\n",       # 换行
            "。",       # 中文句号
            "！",       # 中文感叹号
            "？",       # 中文问号
            ".",        # 英文句号
            "!",
            "?",
            "；",       # 中文分号
            ";",
            "，",       # 中文逗号
            ",",
            " ",        # 空格
            "",         # 字符级（最低优先级）
        ],
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        length_function=len,
        is_separator_regex=False,
    )


# ============================================================
# 条款感知切分 —— 教务规章的核心诉求
# ============================================================

# 匹配「第一条」「第十二条」「第 3 条」等条款起始位置（零宽断言，不吞掉内容）
_CLAUSE_RE = re.compile(r"(?=第[一二三四五六七八九十百零〇\d]+\s*条)")
_CLAUSE_NO_RE = re.compile(r"^(第[一二三四五六七八九十百零〇\d]+\s*条)")


def split_into_clauses(text: str) -> list[tuple[str, str]]:
    """
    按「第X条」把长文切成语义单元

    为什么需要：
    定长分块会把「第十二条」和它的正文切到两个 chunk 里，检索命中后无法回答
    "依据哪一条"。先按条切分，再对超长条文做二次切分，才能把引用精确到条款。

    Returns:
        [(条款号, 条文内容)]，无条款标记时返回空列表
    """
    if not text or not _CLAUSE_RE.search(text):
        return []

    segments: list[tuple[str, str]] = []
    for part in _CLAUSE_RE.split(text):
        part = part.strip()
        if not part:
            continue
        m = _CLAUSE_NO_RE.match(part)
        segments.append((m.group(1).strip() if m else "", part))
    return segments


# 一级标题「一、」「二、」，二级标题「（一）」「（二）」
# 注意只认行首，且一级标题的字号顺序不可靠，这里不做数值校验
_SECTION_RE = re.compile(r"^([一二三四五六七八九十]{1,3}、)\s*(\S.{0,40})$")
_SUBSECTION_RE = re.compile(r"^(（[一二三四五六七八九十]{1,3}）)\s*(\S.{0,40})$")


def split_into_sections(text: str) -> list[tuple[str, str]]:
    """
    按「一、」「（一）」标题把长文切成语义单元

    为什么需要：
    培养方案、通知类文档用的是「一、指导思想」而不是「第X条」，
    只按条款切会整篇落到一个 chunk 里，检索命中后既定位不到章节，
    也会因为 chunk 过大被截断。这里把一级标题当前缀、二级标题当后缀，
    拼成「三、课程结构及学分要求 ·（二）通识课」这种可读的定位标签。

    Returns:
        [(章节标签, 章节内容)]，无标题标记时返回空列表
    """
    if not text:
        return []

    lines = text.split("\n")
    segments: list[tuple[str, str]] = []
    top = ""      # 当前一级标题
    sub = ""      # 当前二级标题
    buf: list[str] = []
    started = False

    def flush() -> None:
        body = "\n".join(buf).strip()
        if not body:
            return
        label = " · ".join(x for x in (top, sub) if x)
        segments.append((label, body))

    for line in lines:
        stripped = line.strip()
        m_top = _SECTION_RE.match(stripped)
        m_sub = _SUBSECTION_RE.match(stripped)
        # 标题行通常很短；超过 40 字的是正文里恰好以「一、」开头的句子
        is_heading = bool(m_top or m_sub) and len(stripped) <= 42
        if is_heading:
            flush()
            buf = []
            started = True
            if m_top:
                top, sub = m_top.group(1) + m_top.group(2).strip(), ""
            else:
                sub = m_sub.group(1) + m_sub.group(2).strip()
            buf.append(stripped)
            continue
        buf.append(line)

    flush()

    if not started:
        return []
    return segments


def split_text_with_metadata(
    text: str,
    doc_id: str,
    title: str,
    source_metadata: dict = None,
) -> tuple[list[str], list[dict]]:
    """
    分块并附带完整 metadata

    流程：
    1. 有「第X条」标记 → 先按条款切成语义单元；否则按「一、（一）」章节切；
       两者都没有 → 整篇作为单元
    2. 每个单元若超过 chunk_size，再交给 LangChain TextSplitter 二次切分
    3. 同一条款被切开的多个 chunk 共享 clause_no，引用仍能落到条款

    Args:
        text: 要分块的文本
        doc_id: 文档 ID
        title: 文档标题
        source_metadata: 来源元数据（文件名、页码、doc_type、grade_years 等）

    Returns:
        (chunks, metadatas) — 文本块列表和对应的 metadata 列表
    """
    if not text or not text.strip():
        return [], []

    splitter = _get_text_splitter()
    base_meta = {"doc_id": doc_id, "title": title, **(source_metadata or {})}

    segments = split_into_clauses(text) or split_into_sections(text) or [("", text)]

    chunks: list[str] = []
    metadatas: list[dict] = []

    for clause_no, segment in segments:
        doc_meta = dict(base_meta)
        if clause_no:
            doc_meta["clause_no"] = clause_no

        langchain_docs = splitter.create_documents(
            texts=[segment], metadatas=[doc_meta]
        )
        for lc_doc in langchain_docs:
            chunks.append(lc_doc.page_content)
            chunk_meta = dict(lc_doc.metadata)
            chunk_meta["clause_no"] = clause_no
            metadatas.append(chunk_meta)

    # 全局块序号（跨条款连续编号，便于按顺序回溯原文）
    total = len(chunks)
    for i, meta in enumerate(metadatas):
        meta["chunk_idx"] = i
        meta["total_chunks"] = total

    return chunks, metadatas
