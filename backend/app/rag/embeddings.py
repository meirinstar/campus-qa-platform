"""
文本向量化服务
方案：DeepSeek API 优先 → TF-IDF 轻量回退
"""
import numpy as np
from functools import lru_cache
from app.core.config import get_settings

settings = get_settings()

# TF-IDF 相关（懒加载）
_tfidf_vectorizer = None
_tfidf_fitted = False


def _get_tfidf():
    """懒加载 TF-IDF 向量器（sklearn）"""
    global _tfidf_vectorizer
    if _tfidf_vectorizer is None:
        from sklearn.feature_extraction.text import TfidfVectorizer
        _tfidf_vectorizer = TfidfVectorizer(
            analyzer='char_wb',
            ngram_range=(2, 4),
            min_df=1,
            max_features=1024,
        )
    return _tfidf_vectorizer


class EmbeddingService:
    """文本向量化：API 优先，TF-IDF 回退"""

    def __init__(self):
        # 动态获取配置：避免模块级 settings 快照导致运行期修改环境变量不生效
        self._settings = get_settings()
        self._use_api = bool(self._settings.embedding_api_key)
        self._dim = 1024  # TF-IDF 特征维度

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """批量文本向量化"""
        if not texts:
            return []

        if self._use_api:
            try:
                return self._embed_api(texts)
            except Exception:
                pass

        return self._embed_tfidf(texts)

    def embed_query(self, text: str) -> list[float]:
        """单条查询向量化"""
        return self.embed_texts([text])[0]

    def _embed_api(self, texts: list[str]) -> list[list[float]]:
        """DeepSeek / OpenAI 兼容 Embedding API"""
        import httpx

        # 截断长文本避免超出 token 限制
        truncated = [t[:2000] for t in texts]

        response = httpx.post(
            f"{self._settings.embedding_base_url}/embeddings",
            headers={"Authorization": f"Bearer {self._settings.embedding_api_key}"},
            json={"model": self._settings.embedding_model, "input": truncated},
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        return [item["embedding"] for item in data["data"]]

    def _embed_tfidf(self, texts: list[str]) -> list[list[float]]:
        """TF-IDF 字符 n-gram 向量化（无需下载模型）"""
        global _tfidf_fitted
        vectorizer = _get_tfidf()

        try:
            if not _tfidf_fitted:
                vectors = vectorizer.fit_transform(texts)
                _tfidf_fitted = True
            else:
                vectors = vectorizer.transform(texts)
                # 若当前批次中存在与既有词表完全无交集的文本（全零行），
                # 重建词表以保证每行都得到有效向量（避免查询/新文档全零退化）
                if texts and (vectors.getnnz(axis=1) == 0).any():
                    vectors = vectorizer.fit_transform(texts)

            # 转为稠密数组，填充到固定维度
            dense = vectors.toarray()
            result = []
            for row in dense:
                vec = list(row.astype(float))
                # 填充或截断到 _dim
                if len(vec) < self._dim:
                    vec.extend([0.0] * (self._dim - len(vec)))
                else:
                    vec = vec[:self._dim]
                # 归一化
                norm = np.linalg.norm(vec)
                if norm > 0:
                    vec = (np.array(vec) / norm).tolist()
                result.append(vec)
            return result
        except Exception:
            # 终极回退：简单哈希向量
            return [self._simple_hash(t) for t in texts]

    def _simple_hash(self, text: str) -> list[float]:
        """简单哈希向量（极端回退）"""
        import hashlib
        vec = []
        for i in range(self._dim // 8):
            h = hashlib.md5(f"{text}_{i}".encode()).hexdigest()
            for c in h[:16]:
                vec.append(ord(c) / 255.0)
        return vec[:self._dim]


@lru_cache()
def get_embedding_service() -> EmbeddingService:
    return EmbeddingService()
