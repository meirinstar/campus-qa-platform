"""
异步索引任务 — Celery Worker 中执行
支持：批量重建索引、新增文档异步索引、删除文档清理向量

设计要点：
- 复用 knowledge_service.index_document()，与同步路径完全一致的分块/元数据逻辑
- 状态机 pending → indexing → ready/failed，失败原因写进 error_msg，前端可展示
- 用 asyncio.run()（而不是 get_event_loop().run_until_complete），
  Python 3.12+ 没有运行中的 loop 时 get_event_loop 会抛 RuntimeError
"""
import asyncio
import logging

from .celery_app import celery_app

logger = logging.getLogger(__name__)


async def _index_one(db, doc_id: str) -> None:
    """索引单个文档并维护状态（异常向上抛，由 Celery 决定是否重试）"""
    from app.models.knowledge import STATUS_FAILED, STATUS_INDEXING
    from app.services import knowledge_service

    doc = await knowledge_service.get_doc_by_id(db, doc_id)
    if not doc:
        raise LookupError(f"文档 {doc_id} 不存在")

    doc.status = STATUS_INDEXING
    await db.commit()

    try:
        await knowledge_service.index_document(db, doc)
        await db.commit()
        logger.info(f"文档 {doc_id} 索引完成，{doc.chunk_count} 个分块")
    except Exception as exc:
        # 回滚后重新取一次，避免 session 里是脏对象
        await db.rollback()
        fresh = await knowledge_service.get_doc_by_id(db, doc_id)
        if fresh:
            fresh.status = STATUS_FAILED
            fresh.error_msg = str(exc)[:490]
            await db.commit()
        logger.error(f"文档 {doc_id} 索引失败: {exc}")
        raise


async def _reindex_many(doc_ids: list[str]) -> list[str]:
    """返回索引失败的文档 ID 列表"""
    from app.core.database import async_session

    failed: list[str] = []
    async with async_session() as db:
        for doc_id in doc_ids:
            try:
                await _index_one(db, doc_id)
            except Exception:
                failed.append(doc_id)
    return failed


@celery_app.task(bind=True, max_retries=3, default_retry_delay=60)
def reindex_documents(self, doc_ids: list[str]):
    """
    异步重建指定文档的向量索引

    流程：置为 indexing → 分块 → 嵌入 → 删除旧向量 → 写入新向量 → ready
    失败处理：记录 failed + error_msg，并把未成功的文档交给 Celery 重试
    """
    try:
        failed = asyncio.run(_reindex_many(doc_ids))
    except Exception as exc:
        logger.error(f"批量索引任务异常，将重试: {exc}")
        raise self.retry(exc=exc)

    if failed:
        if self.request.retries < self.max_retries:
            logger.warning(f"{len(failed)} 个文档索引失败，{self.default_retry_delay}s 后重试")
            raise self.retry(exc=RuntimeError(f"索引失败: {failed}"))
        logger.error(f"已达最大重试次数，仍有文档索引失败: {failed}")

    return {"total": len(doc_ids), "failed": failed}


@celery_app.task(bind=True, max_retries=3, default_retry_delay=30)
def index_single_document(self, doc_id: str):
    """异步索引单个文档（上传接口使用）"""
    try:
        failed = asyncio.run(_reindex_many([doc_id]))
    except Exception as exc:
        raise self.retry(exc=exc)

    if failed:
        raise self.retry(exc=RuntimeError(f"文档 {doc_id} 索引失败"))


@celery_app.task(bind=True, max_retries=2, default_retry_delay=30)
def delete_document_vectors(self, doc_id: str):
    """
    异步清理指定文档的向量数据
    适用场景：文档被删除后确保向量数据也被清理
    """
    try:
        from app.rag.retriever import retriever

        retriever.delete_documents(doc_id)
        logger.info(f"已异步清理文档 {doc_id} 的向量数据")
    except Exception as exc:
        logger.error(f"清理文档 {doc_id} 向量失败: {exc}")
        raise self.retry(exc=exc)
