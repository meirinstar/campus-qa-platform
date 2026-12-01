"""
结果重排序：对检索结果进行二次排序，提升最相关文档的排名
"""
import re
from collections import Counter


class RerankerService:
    """文档重排序器"""

    def __init__(self):
        self._cross_encoder = None

    def _try_load_cross_encoder(self):
        """Skip cross-encoder to avoid long downloads. Always use heuristics."""
        return None

    def rerank(self, query: str, documents: list[dict]) -> list[dict]:
        """对文档重新排序"""
        if not documents:
            return []

        model = self._try_load_cross_encoder()
        if model:
            return self._cross_encoder_rerank(model, query, documents)
        return self._heuristic_rerank(query, documents)

    def _cross_encoder_rerank(
        self, model, query: str, documents: list[dict]
    ) -> list[dict]:
        """使用 Cross-encoder 重排序"""
        pairs = [(query, doc["content"]) for doc in documents]
        scores = model.predict(pairs)
        for doc, score in zip(documents, scores):
            doc["score"] = float(score)
        return sorted(documents, key=lambda d: d["score"], reverse=True)

    def _heuristic_rerank(self, query: str, documents: list[dict]) -> list[dict]:
        """基于关键词重叠的启发式重排序（中文友好）

        使用 unigram + bigram 双重重叠：
        - bigram 对中文（如 "华为"）更鲁棒，避免逐字重叠比例过低
        - 相关性权重（0.9）远高于原始分数（0.1），保证语义相关性主导排序
        """
        q = query.replace(" ", "").lower()
        q_unigrams = set(q)
        q_bigrams = set(q[i:i + 2] for i in range(len(q) - 1))
        # 归一化基数：unigram 0.3 + bigram 0.7 加权
        q_norm = max(len(q_unigrams) * 0.3 + len(q_bigrams) * 0.7, 1.0)

        for doc in documents:
            content = doc.get("content", "") or ""
            content_lower = content.lower()
            c = content_lower.replace(" ", "")
            c_unigrams = set(c)
            c_bigrams = set(c[i:i + 2] for i in range(len(c) - 1))

            # 关键词重叠度（unigram + bigram 加权）
            uni_hit = len(q_unigrams & c_unigrams)
            bi_hit = len(q_bigrams & c_bigrams)
            overlap_ratio = (uni_hit * 0.3 + bi_hit * 0.7) / q_norm

            # 精确匹配加分：必须是「有匹配才加分」，不能给一个非零底数。
            # 早期版本写成 1.5/1.0，导致完全不相关的文档也白得 0.2 底分
            # （实测「今天食堂吃什么」仍有 0.207），拒答阈值因此形同虚设。
            exact_bonus = 0.3 if query.strip().lower() in content_lower else 0.0

            # 关键词密度
            keyword_density = self._keyword_density(query, content)

            # 综合评分：相关性权重 0.9，原始分数仅占 0.1
            original_score = doc.get("score", 0.5)
            relevance = overlap_ratio * 0.6 + keyword_density * 0.2 + exact_bonus
            doc["score"] = max(0.0, min(1.0, original_score * 0.1 + relevance * 0.9))

        return sorted(documents, key=lambda d: d["score"], reverse=True)

    def _keyword_density(self, query: str, content: str) -> float:
        """计算查询关键词在文档中的密度"""
        # 提取查询中的关键词（2字及以上）
        keywords = []
        for i in range(len(query)):
            for j in range(i + 2, min(i + 6, len(query) + 1)):
                keywords.append(query[i:j])

        count = sum(1 for kw in keywords if kw in content)
        return min(count / max(len(keywords), 1), 1.0)
