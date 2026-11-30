"""
测试 app.rag.reranker — 文档重排序服务
启发式模式（默认），无需加载 Cross-encoder 模型
"""
import pytest
from app.rag.reranker import RerankerService


class TestRerankerService:
    """RerankerService 重排序功能"""

    @pytest.fixture
    def reranker(self):
        return RerankerService()

    @pytest.fixture
    def sample_docs(self):
        return [
            {
                "chunk_id": "doc1_chunk_0",
                "doc_id": "doc1",
                "content": "第六条 必修课考核不及格者，可参加下一学期开学初的补考；补考仍不及格者，须重修该课程。",
                "score": 0.85,
            },
            {
                "chunk_id": "doc2_chunk_0",
                "doc_id": "doc2",
                "content": "每学期最多选修 30 学分，退课须在第 8 周前办理，逾期不予受理。",
                "score": 0.45,
            },
            {
                "chunk_id": "doc3_chunk_0",
                "doc_id": "doc3",
                "content": "平均学分绩点低于 2.0 者不授予学士学位，毕业论文不合格者同样不授予。",
                "score": 0.60,
            },
        ]

    def test_empty_docs_returns_empty(self, reranker):
        """空文档列表返回空列表"""
        result = reranker.rerank("测试查询", [])
        assert result == []

    def test_single_doc_unchanged(self, reranker):
        """单个文档重排序后仍为单个"""
        docs = [{"chunk_id": "c1", "doc_id": "d1", "content": "测试内容", "score": 0.8}]
        result = reranker.rerank("测试", docs)
        assert len(result) == 1
        assert result[0]["chunk_id"] == "c1"

    def test_rerank_by_relevance(self, reranker, sample_docs):
        """检索「补考不及格怎么重修」时，条款文档应排在最前面"""
        query = "补考不及格怎么重修"
        result = reranker.rerank(query, sample_docs)

        # 含补考/重修条款的文档应该排第一
        assert result[0]["doc_id"] == "doc1"
        # 所有文档仍存在
        assert len(result) == 3

    def test_rerank_credit_query(self, reranker, sample_docs):
        """检索选课学分时，选课办法应排在最前面"""
        query = "一学期最多能选多少学分"
        result = reranker.rerank(query, sample_docs)

        assert result[0]["doc_id"] == "doc2"

    def test_rerank_preserves_all_docs(self, reranker, sample_docs):
        """重排序保留所有文档"""
        result = reranker.rerank("学分", sample_docs)
        assert len(result) == len(sample_docs)
        doc_ids = {d["doc_id"] for d in result}
        assert doc_ids == {"doc1", "doc2", "doc3"}

    def test_exact_match_boost(self, reranker):
        """精确匹配应该有更高的分数"""
        docs = [
            {"chunk_id": "c1", "doc_id": "d1", "content": "学士学位授予条件", "score": 0.5},
            {"chunk_id": "c2", "doc_id": "d2", "content": "其他教务通知", "score": 0.9},
        ]
        query = "学士学位"
        result = reranker.rerank(query, docs)
        # 精确包含查询文本的文档应该排前面
        assert result[0]["chunk_id"] == "c1"

    def test_scores_are_updated(self, reranker, sample_docs):
        """重排序后 score 字段被更新"""
        result = reranker.rerank("学分", sample_docs)
        for doc in result:
            assert "score" in doc
            assert isinstance(doc["score"], float)
            # 分数应在 [0, 1] 范围内
            assert 0.0 <= doc["score"] <= 1.0

    def test_scores_sorted_descending(self, reranker, sample_docs):
        """结果按分数降序排列"""
        result = reranker.rerank("测试查询", sample_docs)
        scores = [d["score"] for d in result]
        assert scores == sorted(scores, reverse=True)

    def test_empty_query(self, reranker, sample_docs):
        """空查询不应报错"""
        result = reranker.rerank("", sample_docs)
        assert len(result) == len(sample_docs)


class TestKeywordDensity:
    """关键词密度计算"""

    @pytest.fixture
    def reranker(self):
        return RerankerService()

    def test_keyword_present(self, reranker):
        """关键词在内容中存在"""
        density = reranker._keyword_density("补考重修", "补考重修办理流程")
        assert density > 0

    def test_keyword_absent(self, reranker):
        """关键词不在内容中"""
        density = reranker._keyword_density("补考", "选课管理办法")
        assert density == 0.0

    def test_density_max_one(self, reranker):
        """密度最大不超过 1.0"""
        density = reranker._keyword_density("A", "A" * 1000)
        assert density <= 1.0

    def test_short_query(self, reranker):
        """短于2字符的查询不会提取关键词"""
        density = reranker._keyword_density("A", "ABCDEF")
        assert density == 0.0  # 没有 >=2 字的关键词
