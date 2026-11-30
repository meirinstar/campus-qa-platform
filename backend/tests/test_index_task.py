"""
Celery 索引任务的状态机测试（不需要真正的 Redis / worker）

直接调用任务内部的 _index_one()，验证：
- 成功后 chunk_count > 0、status=ready
- 失败后 status=failed 且 error_msg 有内容
"""
import pytest

# 确保所有 ORM 模型在 test_db 建表前已注册到 Base.metadata
import app.models  # noqa: F401


async def _create_doc(doc_id_holder: dict, content: str = "第一条 考生须提前十五分钟入场。\n第二条 迟到超过三十分钟不得入场。"):
    from app.core.database import async_session
    from app.models.knowledge import KnowledgeDoc

    async with async_session() as db:
        doc = KnowledgeDoc(
            title="考场规则",
            content=content,
            file_type="txt",
            doc_type="regulation",
            grade_years="all",
            status="pending",
        )
        db.add(doc)
        await db.commit()
        doc_id_holder["id"] = doc.id
    return doc_id_holder["id"]


async def _load(doc_id: str):
    from app.core.database import async_session
    from app.services import knowledge_service

    async with async_session() as db:
        return await knowledge_service.get_doc_by_id(db, doc_id)


async def test_index_one_marks_ready(test_db):
    from app.core.database import async_session
    from tasks.index_task import _index_one

    doc_id = await _create_doc({})

    async with async_session() as db:
        await _index_one(db, doc_id)

    doc = await _load(doc_id)
    assert doc.status == "ready"
    assert doc.chunk_count >= 1
    assert doc.indexed_at is not None
    assert doc.error_msg is None

    # 向量确实写进去了（BM25 冷启动能从向量库读回来）
    from app.rag.retriever import retriever

    retriever.ensure_fresh(force=True)
    assert any(item["doc_id"] == doc_id for item in retriever._chunks_meta)

    # 清理，避免污染其它用例
    async with async_session() as db:
        from app.services import knowledge_service

        await knowledge_service.delete_knowledge(db, doc_id)
        await db.commit()


async def test_index_one_marks_failed(test_db, monkeypatch):
    from app.core.database import async_session
    from app.services import knowledge_service
    from tasks.index_task import _index_one

    doc_id = await _create_doc({})

    async def boom(db, doc):
        raise RuntimeError("embedding 服务不可用")

    monkeypatch.setattr(knowledge_service, "index_document", boom)

    with pytest.raises(RuntimeError):
        async with async_session() as db:
            await _index_one(db, doc_id)

    doc = await _load(doc_id)
    assert doc.status == "failed"
    assert "embedding" in doc.error_msg


async def test_index_one_missing_doc_raises(test_db):
    from app.core.database import async_session
    from tasks.index_task import _index_one

    with pytest.raises(LookupError):
        async with async_session() as db:
            await _index_one(db, "not-exist-id")
