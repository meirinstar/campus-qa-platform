"""
BM25 索引一致性测试

这里验证的是"混合检索在跨进程/重启后仍然正确"这个容易漏掉的点：
BM25 是内存结构，向量库是持久化的，两者不同步时混合检索会静默退化成纯向量检索。
"""
import chromadb
import pytest
from chromadb.config import Settings as ChromaSettings

from app.rag.retriever import HybridRetriever


def _make_retriever(path) -> HybridRetriever:
    """构造一个指向临时目录的检索器（避免污染真实 chroma_data）"""
    retriever = HybridRetriever()
    retriever._client = chromadb.PersistentClient(
        path=str(path),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    return retriever


def _add(retriever: HybridRetriever, doc_id: str, texts: list[str], **meta):
    embeddings = [[float(i + 1), 1.0, 0.0] for i in range(len(texts))]
    metadatas = [
        {"title": meta.get("title", "学籍管理规定"), **meta} for _ in texts
    ]
    retriever.add_documents(doc_id, texts, embeddings, metadatas)


class TestColdStart:
    def test_rebuilds_bm25_from_vector_store(self, tmp_path):
        """新进程（新实例）冷启动时能从向量库恢复 BM25"""
        first = _make_retriever(tmp_path)
        _add(first, "d1", ["第六条 必修课不及格可补考。", "第七条 补考仍不及格须重修。"],
             clause_no="第六条", doc_type="regulation", grade_years="2023,2024")

        second = _make_retriever(tmp_path)
        assert second._bm25 is None  # 冷启动时没有任何内存索引

        second.ensure_fresh()
        assert second._bm25 is not None
        assert len(second._chunks_meta) == 2
        # 元数据要能完整恢复，否则条款级引用会丢
        item = second._chunks_meta[0]
        assert item["clause_no"] == "第六条"
        assert item["doc_type"] == "regulation"
        assert item["grade_years"] == "2023,2024"

    def test_empty_store_is_safe(self, tmp_path):
        retriever = _make_retriever(tmp_path)
        retriever.ensure_fresh()
        assert retriever._chunks_meta == []
        assert retriever._bm25 is None


class TestCrossProcessRefresh:
    def test_detects_write_from_another_process(self, tmp_path):
        """API 进程能感知 worker 进程写入的新文档"""
        api = _make_retriever(tmp_path)
        _add(api, "d1", ["第一条 入学与注册。"])
        assert len(api._chunks_meta) == 1

        # 模拟另一个进程（Celery worker）写入
        worker = _make_retriever(tmp_path)
        _add(worker, "d2", ["第二条 转专业。"], title="转专业管理办法")

        # 让 API 进程绕过 TTL 立刻检查版本
        api._last_version_check = -1e9
        api.ensure_fresh()
        assert len(api._chunks_meta) == 2
        assert {c["doc_id"] for c in api._chunks_meta} == {"d1", "d2"}

    def test_detects_delete_from_another_process(self, tmp_path):
        api = _make_retriever(tmp_path)
        _add(api, "d1", ["第一条 入学与注册。"])
        _add(api, "d2", ["第二条 转专业。"])

        worker = _make_retriever(tmp_path)
        worker.delete_documents("d1")

        api._last_version_check = -1e9
        api.ensure_fresh()
        assert [c["doc_id"] for c in api._chunks_meta] == ["d2"]

    def test_version_check_respects_ttl(self, tmp_path):
        """TTL 内的写入不会触发重建（避免每次查询都全量重建）"""
        api = _make_retriever(tmp_path)
        _add(api, "d1", ["第一条 入学与注册。"])
        api.ensure_fresh()
        api._last_version_check = 1e18  # 假装刚刚检查过

        worker = _make_retriever(tmp_path)
        _add(worker, "d2", ["第二条 转专业。"])

        api.ensure_fresh()
        assert len(api._chunks_meta) == 1  # TTL 内不刷新

        api._last_version_check = -1e9
        api.ensure_fresh()
        assert len(api._chunks_meta) == 2

    def test_reindex_does_not_duplicate(self, tmp_path):
        """同一文档重复索引不会产生重复分块（先删后加）"""
        api = _make_retriever(tmp_path)
        _add(api, "d1", ["第一条 入学与注册。"])
        api.delete_documents("d1")
        _add(api, "d1", ["第一条 入学与注册（修订）。"])
        assert len(api._chunks_meta) == 1


class TestChatFilters:
    """请求参数 → 检索过滤器的组装"""

    def test_no_filters_returns_none(self):
        from app.api.v1.chat import build_filters

        assert build_filters(None, None) is None
        assert build_filters("", "") is None

    def test_doc_type_only(self):
        from app.api.v1.chat import build_filters

        assert build_filters("regulation", None) == {"doc_type": "regulation"}

    def test_both_filters(self):
        from app.api.v1.chat import build_filters

        assert build_filters("program", "2023") == {
            "doc_type": "program",
            "grade": "2023",
        }

class TestFilterMatching:
    """检索结果的后置过滤规则"""

    def test_grade_filter_excludes_other_years(self):
        assert HybridRetriever._match_filters(
            {"grade_years": "2023,2024"}, {"grade": "2023"}
        )
        assert not HybridRetriever._match_filters(
            {"grade_years": "2023,2024"}, {"grade": "2022"}
        )

    def test_all_scope_matches_any_grade(self):
        assert HybridRetriever._match_filters({"grade_years": "all"}, {"grade": "2021"})

    def test_missing_doc_type_is_treated_as_generic(self):
        """缺失 doc_type 的旧数据不因过滤被误杀"""
        assert HybridRetriever._match_filters({}, {"doc_type": "regulation"})
