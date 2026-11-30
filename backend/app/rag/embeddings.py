"""
文本向量化服务
方案：Embedding API 优先 → 字符 n-gram 哈希向量回退（无需词表）
"""
import numpy as np
from functools import lru_cache
from app.core.config import get_settings

settings = get_settings()

# 哈希向量器（懒加载，无状态）
_vectorizer = None


def _get_vectorizer():
    """
    懒加载字符 n-gram 哈希向量器（sklearn）

    为什么不用 TfidfVectorizer：
    TF-IDF 依赖 fit 出来的词表，而本项目是「先入库、后查询」的在线场景，
    词表会持续漂移：
      1. 新文档/查询含词表外字符时整行为 0，相似度失去意义；
      2. 重建词表后，已入库向量与新向量不在同一特征空间，检索变随机；
      3. 多进程（API / Celery worker）各自 fit，向量空间互不相通。
    HashingVectorizer 把 n-gram 直接哈希到固定 1024 维，没有词表，
    同一文本在任何进程、任何时刻都得到同一向量。
    """
    global _vectorizer
    if _vectorizer is None:
        from sklearn.feature_extraction.text import HashingVectorizer
        _vectorizer = HashingVectorizer(
            analyzer="char_wb",      # 字符级 n-gram，中文无需分词
            ngram_range=(2, 4),
            n_features=1024,         # 与历史维度一致，无需改库
            norm="l2",               # 单位向量，内积即余弦相似度
            alternate_sign=False,    # 保持非负，避免哈希正负抵消
            dtype=np.float32,
        )
    return _vectorizer


class EmbeddingService:
    """文本向量化：API 优先，哈希向量回退"""

    def __init__(self):
        # 动态获取配置：避免模块级 settings 快照导致运行期修改环境变量不生效
        self._settings = get_settings()
        self._use_api = bool(self._settings.embedding_api_key)
        self._dim = 1024  # 向量维度

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """批量文本向量化"""
        if not texts:
            return []

        if self._use_api:
            try:
                return self._embed_api(texts)
            except Exception:
                pass

        return self._embed_local(texts)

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

    def _embed_local(self, texts: list[str]) -> list[list[float]]:
        """字符 n-gram 哈希向量（无词表，无需下载模型）"""
        try:
            vectorizer = _get_vectorizer()
            dense = vectorizer.transform(texts).toarray()

            result = []
            for row in dense:
                vec = list(row.astype(float))
                # 填充或截断到 _dim
                if len(vec) < self._dim:
                    vec.extend([0.0] * (self._dim - len(vec)))
                else:
                    vec = vec[:self._dim]
                # 归一化（HashingVectorizer 已做 l2，这里兜底）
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
