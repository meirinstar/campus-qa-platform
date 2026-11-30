"""
测试 app.rag.embeddings — 文本向量化服务
使用 TF-IDF 模式（无需 API Key），验证三级降级机制
"""
import pytest
from app.rag.embeddings import EmbeddingService, get_embedding_service


class TestEmbeddingService:
    """EmbeddingService 向量化功能（本地 TF-IDF 模式）"""

    @pytest.fixture
    def service(self):
        """创建新的 EmbeddingService 实例"""
        return EmbeddingService()

    def test_embed_single_text(self, service):
        """单文本向量化返回正确维度"""
        result = service.embed_texts(["测试商品文本"])
        assert len(result) == 1
        assert len(result[0]) == 1024  # TF-IDF 固定 1024 维
        # 所有值应为浮点数
        assert all(isinstance(v, float) for v in result[0])

    def test_embed_multiple_texts(self, service):
        """批量文本向量化"""
        texts = ["商品A描述", "商品B描述", "商品C描述"]
        result = service.embed_texts(texts)
        assert len(result) == 3
        for vec in result:
            assert len(vec) == 1024

    def test_embed_empty_list(self, service):
        """空列表返回空列表"""
        result = service.embed_texts([])
        assert result == []

    def test_embed_query(self, service):
        """embed_query 返回正确维度的单个向量"""
        vec = service.embed_query("iPhone 16 价格")
        assert len(vec) == 1024
        assert isinstance(vec, list)
        assert all(isinstance(v, float) for v in vec)

    def test_vectors_are_normalized(self, service):
        """TF-IDF 向量应该被 L2 归一化（模长 ≈ 1.0）"""
        import math
        texts = ["测试文本内容", "另一段不同的文本"]
        result = service.embed_texts(texts)
        for vec in result:
            norm = math.sqrt(sum(v * v for v in vec))
            # 归一化后模长应为 1.0（或 0.0 如果全零）
            assert norm == pytest.approx(1.0, abs=0.01) or norm == pytest.approx(0.0)

    def test_different_texts_different_vectors(self, service):
        """不同文本产生不同向量"""
        vec1 = service.embed_query("iPhone 手机")
        vec2 = service.embed_query("笔记本电脑 联想")
        # 两个向量不应该完全相同
        assert vec1 != vec2

    def test_same_text_same_vector(self, service):
        """相同文本产生相同向量（TF-IDF 是确定性的）"""
        text = "华为 Mate 70 Pro 手机"
        vec1 = service.embed_query(text)
        vec2 = service.embed_query(text)
        assert vec1 == vec2

    def test_long_text_truncation_handled(self, service):
        """长文本不会出错（API 模式会截断，TF-IDF 也能处理）"""
        long_text = "这是一个很长的商品描述，" * 200  # ~2000 字符
        vec = service.embed_query(long_text)
        assert len(vec) == 1024

    def test_simple_hash_fallback(self, service):
        """简单哈希回退也能返回正确维度"""
        # 所有 EmbeddingService 实例都有 _simple_hash 方法
        vec = service._simple_hash("任意文本")
        assert len(vec) == 1024

    def test_tfidf_vectors_with_chinese(self, service):
        """中文文本向量化"""
        texts = [
            "iPhone 16 Pro Max 256GB 深空黑色 价格 ¥9,999",
            "华为 Mate 70 Pro 512GB 雅丹黑 卫星通信",
            "小米 15 Ultra 1TB 白色 徕卡影像",
        ]
        result = service.embed_texts(texts)
        assert len(result) == 3
        # 不同商品描述应有不同的向量表示
        assert result[0] != result[1]
        assert result[1] != result[2]


class TestEmbeddingServiceSingleton:
    """全局单例测试"""

    def test_get_embedding_service_returns_singleton(self):
        """get_embedding_service 应返回同一实例（lru_cache）"""
        s1 = get_embedding_service()
        s2 = get_embedding_service()
        assert s1 is s2

    def test_service_uses_tfidf_when_no_api_key(self, monkeypatch):
        """无 EMBEDDING_API_KEY 时使用 TF-IDF 模式"""
        monkeypatch.setenv("EMBEDDING_API_KEY", "")
        # 清除缓存以获取新实例
        from app.core.config import get_settings
        get_settings.cache_clear()
        from app.rag.embeddings import get_embedding_service
        get_embedding_service.cache_clear()

        service = get_embedding_service()
        assert service._use_api is False

    def test_service_uses_api_when_key_present(self, monkeypatch):
        """有 EMBEDDING_API_KEY 时标记为 API 模式"""
        monkeypatch.setenv("EMBEDDING_API_KEY", "sk-test-key-123")
        from app.core.config import get_settings
        get_settings.cache_clear()
        from app.rag.embeddings import get_embedding_service
        get_embedding_service.cache_clear()

        service = get_embedding_service()
        assert service._use_api is True
