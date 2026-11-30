"""
RAG 评估服务 — 检索质量 + 回答质量

评估维度：
1. 检索质量（Retrieval Metrics）
   - Hit@K：Top-K 结果中是否包含至少一个相关文档
   - MRR (Mean Reciprocal Rank)：第一个相关文档出现位置的倒数均值
   - Recall@K：检索到的相关文档占所有相关文档的比例
   - Precision@K：Top-K 中相关文档的占比

2. 回答质量（Answer Quality — 规则化评估，无需 LLM）
   - 关键词覆盖率：答案中出现了多少期望关键词
   - 引用存在率：需要引用时是否提供了引用
   - 答案有效性：答案是否非空且有一定长度

设计原则：
- 所有指标基于规则计算，零 API 调用，可集成 CI
- 评估数据集独立维护（JSON），方便扩展
- 结果可对比：修改 RAG 参数后重新跑评估，看指标变化
"""

import json
import os
import logging
from typing import Optional
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# ============================================================
# 数据结构
# ============================================================

@dataclass
class RetrievalMetrics:
    """单次检索评估结果"""
    query: str
    hit_at_1: bool = False
    hit_at_3: bool = False
    hit_at_5: bool = False
    reciprocal_rank: float = 0.0   # 第一个相关文档的倒数排名
    recall_at_5: float = 0.0       # Top-5 中相关文档数 / 总相关文档数
    precision_at_5: float = 0.0    # Top-5 中相关文档数 / 5
    retrieved_count: int = 0
    relevant_count: int = 0

    @property
    def mrr_contribution(self) -> float:
        """对 MRR 的贡献值"""
        return self.reciprocal_rank


@dataclass
class AnswerQuality:
    """单次回答质量评估"""
    query: str
    keyword_coverage: float = 0.0      # 期望关键词覆盖比例
    has_citations: bool = False        # 是否包含引用
    is_non_empty: bool = False         # 答案非空
    is_reasonable_length: bool = False # 长度合理（50-2000 字符）
    overall_score: float = 0.0         # 综合分（0-1）


@dataclass
class EvalReport:
    """批量评估报告"""
    retrieval: dict = field(default_factory=dict)   # 汇总检索指标
    answer_quality: dict = field(default_factory=dict)  # 汇总回答指标
    details: list = field(default_factory=list)      # 每条查询的详情
    total_queries: int = 0
    passed: int = 0  # 综合达标数


# ============================================================
# 评估数据集加载
# ============================================================

def load_eval_dataset(dataset_path: str = None) -> list[dict]:
    """
    加载评估数据集

    默认从 backend/data/eval_queries.json 加载
    """
    if dataset_path is None:
        dataset_path = os.path.join(
            os.path.dirname(__file__), "..", "..", "data", "eval_queries.json"
        )
        dataset_path = os.path.abspath(dataset_path)

    if not os.path.exists(dataset_path):
        logger.warning(f"评估数据集不存在: {dataset_path}")
        return []

    with open(dataset_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    logger.info(f"加载评估数据集: {len(data)} 条查询")
    return data


# ============================================================
# 检索质量评估
# ============================================================

def evaluate_retrieval(
    query: str,
    retrieved_docs: list[dict],
    relevant_titles: list[str],
    k_values: tuple = (1, 3, 5),
) -> RetrievalMetrics:
    """
    评估单次检索质量

    Args:
        query: 用户查询
        retrieved_docs: 检索返回的文档列表 [{"content": "...", "score": ...}, ...]
        relevant_titles: 标注的相关文档标题列表
        k_values: 评估的 K 值

    Returns:
        RetrievalMetrics 对象
    """
    metrics = RetrievalMetrics(query=query)

    if not retrieved_docs:
        return metrics

    if not relevant_titles:
        # 没有标注相关文档，无法评估
        return metrics

    metrics.retrieved_count = len(retrieved_docs)
    metrics.relevant_count = len(relevant_titles)

    # 转小写方便匹配
    retrieved_texts = [
        doc.get("content", "").lower() for doc in retrieved_docs
    ]

    # 判断每个检索到的文档是否相关（内容中包含相关标题的任意关键词）
    def is_relevant(doc_content: str) -> bool:
        # 文档内容同样去除空格，避免关键词（如 "iPhone16Pro"）与
        # 含空格内容（"iPhone 16 Pro"）匹配失败的问题
        normalized_content = doc_content.replace(" ", "")
        for title in relevant_titles:
            # 提取标题中的关键词（2字及以上）
            keywords = _extract_keywords(title, min_len=3)
            matched = sum(1 for kw in keywords if kw.lower() in normalized_content)
            if matched >= max(1, len(keywords) * 0.3):  # 至少匹配 30% 关键词
                return True
        return False

    # 计算各指标
    hit_positions = []
    relevant_in_top5 = 0

    for i, doc in enumerate(retrieved_docs):
        content = doc.get("content", "").lower()
        if is_relevant(content):
            hit_positions.append(i)
            if i < 5:
                relevant_in_top5 += 1

    # Hit@K
    metrics.hit_at_1 = any(p < 1 for p in hit_positions)
    metrics.hit_at_3 = any(p < 3 for p in hit_positions)
    metrics.hit_at_5 = any(p < 5 for p in hit_positions)

    # MRR
    if hit_positions:
        first_pos = hit_positions[0]
        metrics.reciprocal_rank = 1.0 / (first_pos + 1)

    # Recall@5
    metrics.recall_at_5 = relevant_in_top5 / len(relevant_titles) if relevant_titles else 0.0

    # Precision@5
    top5 = retrieved_docs[:5]
    relevant_in_top5_by_title = 0
    for doc in top5:
        if is_relevant(doc.get("content", "").lower()):
            relevant_in_top5_by_title += 1
    metrics.precision_at_5 = relevant_in_top5_by_title / min(5, len(top5)) if top5 else 0.0

    return metrics


def summarize_retrieval(metrics_list: list[RetrievalMetrics]) -> dict:
    """汇总多次检索评估的结果"""
    if not metrics_list:
        return {}

    n = len(metrics_list)

    return {
        "total_queries": n,
        "hit_at_1": sum(1 for m in metrics_list if m.hit_at_1) / n,
        "hit_at_3": sum(1 for m in metrics_list if m.hit_at_3) / n,
        "hit_at_5": sum(1 for m in metrics_list if m.hit_at_5) / n,
        "mrr": sum(m.reciprocal_rank for m in metrics_list) / n,
        "recall_at_5": sum(m.recall_at_5 for m in metrics_list) / n,
        "precision_at_5": sum(m.precision_at_5 for m in metrics_list) / n,
        "interpretation": _interpret_retrieval(metrics_list),
    }


def _interpret_retrieval(metrics_list: list[RetrievalMetrics]) -> str:
    """对检索指标给出人类可读的解读"""
    if not metrics_list:
        return "无评估数据"

    # 直接计算 MRR，避免与 summarize_retrieval 互相调用导致无限递归
    mrr = sum(m.reciprocal_rank for m in metrics_list) / len(metrics_list)

    if mrr >= 0.8:
        return f"检索质量: 优秀 (MRR={mrr:.2f})。大多数查询的第一个结果就是相关文档。"
    elif mrr >= 0.5:
        return f"检索质量: 良好 (MRR={mrr:.2f})。相关文档通常在前 2-3 位。"
    elif mrr >= 0.3:
        return f"检索质量: 一般 (MRR={mrr:.2f})。建议优化重排序或增加混合检索权重。"
    else:
        return f"检索质量: 需改进 (MRR={mrr:.2f})。建议检查 Embedding 质量和知识库覆盖度。"


# ============================================================
# 回答质量评估（规则化）
# ============================================================

def evaluate_answer_quality(
    query: str,
    answer: str,
    expected_keywords: list[str] = None,
    citations: list = None,
) -> AnswerQuality:
    """
    评估单次回答质量

    规则化评估，不依赖 LLM：
    1. 关键词覆盖率：答案中有多少期望关键词
    2. 引用存在率：SEARCH 类问题是否带引用
    3. 有效性：非空 + 合理长度

    Args:
        query: 用户查询
        answer: LLM 生成的回答
        expected_keywords: 期望答案中应包含的关键词
        citations: 引用列表

    Returns:
        AnswerQuality 对象
    """
    quality = AnswerQuality(query=query)

    # 1. 有效性检查
    quality.is_non_empty = bool(answer and answer.strip())
    answer_len = len(answer) if answer else 0
    quality.is_reasonable_length = 50 <= answer_len <= 3000

    # 2. 关键词覆盖
    if expected_keywords:
        answer_lower = answer.lower() if answer else ""
        matched = sum(1 for kw in expected_keywords if kw.lower() in answer_lower)
        quality.keyword_coverage = matched / len(expected_keywords)

    # 3. 引用检查
    quality.has_citations = bool(citations and len(citations) > 0)

    # 4. 综合评分（加权平均）
    scores = []
    scores.append(1.0 if quality.is_non_empty else 0.0)
    scores.append(1.0 if quality.is_reasonable_length else 0.5)
    if expected_keywords:
        scores.append(quality.keyword_coverage)
    scores.append(1.0 if quality.has_citations else 0.5)

    quality.overall_score = sum(scores) / len(scores)

    return quality


def summarize_answer_quality(quality_list: list[AnswerQuality]) -> dict:
    """汇总多次回答质量评估"""
    if not quality_list:
        return {}

    n = len(quality_list)
    return {
        "total_queries": n,
        "avg_keyword_coverage": sum(q.keyword_coverage for q in quality_list) / n,
        "citation_rate": sum(1 for q in quality_list if q.has_citations) / n,
        "non_empty_rate": sum(1 for q in quality_list if q.is_non_empty) / n,
        "reasonable_length_rate": sum(1 for q in quality_list if q.is_reasonable_length) / n,
        "avg_overall_score": sum(q.overall_score for q in quality_list) / n,
        "interpretation": _interpret_answer(quality_list),
    }


def _interpret_answer(quality_list: list[AnswerQuality]) -> str:
    """对回答质量给出人类可读的解读"""
    if not quality_list:
        return "无评估数据"

    # 直接基于原始数据计算平均分，避免与 summarize_answer_quality 互相调用导致无限递归
    score = sum(q.overall_score for q in quality_list) / len(quality_list)

    if score >= 0.8:
        return f"回答质量: 优秀 (综合分={score:.2f})。关键词覆盖好，引用齐全。"
    elif score >= 0.6:
        return f"回答质量: 良好 (综合分={score:.2f})。偶尔有引用缺失。"
    else:
        return f"回答质量: 需改进 (综合分={score:.2f})。建议检查 LLM prompt 和检索结果质量。"


# ============================================================
# 批量评估
# ============================================================

async def run_full_evaluation(
    retriever_func=None,   # async (query, top_k) → list[dict]
    generator_func=None,   # async (query, docs, history) → (answer, citations)
    dataset_path: str = None,
) -> EvalReport:
    """
    运行完整的 RAG 评估

    Args:
        retriever_func: 检索函数（可选，不提供则只评估回答质量）
        generator_func: 生成函数（可选，不提供则只评估检索质量）
        dataset_path: 数据集路径

    Returns:
        EvalReport 评估报告
    """
    dataset = load_eval_dataset(dataset_path)
    if not dataset:
        return EvalReport(total_queries=0)

    retrieval_metrics_list = []
    answer_quality_list = []
    details = []

    for item in dataset:
        query = item["query"]
        relevant_titles = item.get("relevant_titles", [])
        expected_keywords = item.get("expected_keywords", [])
        detail = {
            "query": query,
            "category": item.get("category", ""),
        }

        # 检索评估
        if retriever_func:
            try:
                docs = await retriever_func(query, top_k=5)
                r_metrics = evaluate_retrieval(query, docs, relevant_titles)
                retrieval_metrics_list.append(r_metrics)
                detail["retrieval"] = {
                    "hit_at_1": r_metrics.hit_at_1,
                    "hit_at_3": r_metrics.hit_at_3,
                    "mrr": r_metrics.reciprocal_rank,
                    "recall@5": r_metrics.recall_at_5,
                }
            except Exception as e:
                logger.error(f"检索评估失败 [{query}]: {e}")
                detail["retrieval"] = {"error": str(e)}

        # 回答质量评估
        if generator_func:
            try:
                answer, citations = await generator_func(query, [], [])
                a_quality = evaluate_answer_quality(
                    query, answer, expected_keywords, citations
                )
                answer_quality_list.append(a_quality)
                detail["answer_quality"] = {
                    "keyword_coverage": a_quality.keyword_coverage,
                    "has_citations": a_quality.has_citations,
                    "overall_score": a_quality.overall_score,
                }
            except Exception as e:
                logger.error(f"回答评估失败 [{query}]: {e}")
                detail["answer_quality"] = {"error": str(e)}

        details.append(detail)

    # 计算通过数（检索 Hit@3 + 回答综合分 > 0.5）
    passed = 0
    for d in details:
        retrieval_ok = d.get("retrieval", {}).get("hit_at_3", False)
        answer_ok = d.get("answer_quality", {}).get("overall_score", 0) > 0.5
        if retrieval_ok or answer_ok:
            passed += 1

    return EvalReport(
        retrieval=summarize_retrieval(retrieval_metrics_list),
        answer_quality=summarize_answer_quality(answer_quality_list),
        details=details,
        total_queries=len(dataset),
        passed=passed,
    )


# ============================================================
# 工具函数
# ============================================================

def _extract_keywords(title: str, min_len: int = 3) -> list[str]:
    """从标题中提取关键词（滑动窗口）"""
    import re
    # 去除标点
    clean = re.sub(r'[^\w一-鿿]', '', title)
    keywords = []
    for i in range(len(clean)):
        for j in range(i + min_len, min(i + 8, len(clean) + 1)):
            keywords.append(clean[i:j])
    # 去重并保留最长的
    return sorted(set(keywords), key=len, reverse=True)[:20]


def print_eval_report(report: EvalReport):
    """格式化打印评估报告"""
    print("=" * 60)
    print("                RAG 系统评估报告")
    print("=" * 60)

    if report.total_queries == 0:
        print("无评估数据（数据集为空或未加载）")
        return

    print(f"\n总查询数: {report.total_queries}")
    print(f"综合达标: {report.passed}/{report.total_queries}")
    print(f"达标率:   {report.passed / report.total_queries * 100:.1f}%")

    if report.retrieval:
        r = report.retrieval
        print(f"\n── 检索质量 ──")
        print(f"  Hit@1:      {r.get('hit_at_1', 0):.2%}")
        print(f"  Hit@3:      {r.get('hit_at_3', 0):.2%}")
        print(f"  Hit@5:      {r.get('hit_at_5', 0):.2%}")
        print(f"  MRR:        {r.get('mrr', 0):.3f}")
        print(f"  Recall@5:   {r.get('recall_at_5', 0):.2%}")
        print(f"  Precision@5:{r.get('precision_at_5', 0):.2%}")
        if r.get("interpretation"):
            print(f"  → {r['interpretation']}")

    if report.answer_quality:
        a = report.answer_quality
        print(f"\n── 回答质量 ──")
        print(f"  关键词覆盖:  {a.get('avg_keyword_coverage', 0):.2%}")
        print(f"  引用率:      {a.get('citation_rate', 0):.2%}")
        print(f"  非空率:      {a.get('non_empty_rate', 0):.2%}")
        print(f"  长度合理率:  {a.get('reasonable_length_rate', 0):.2%}")
        print(f"  综合评分:    {a.get('avg_overall_score', 0):.2f}/1.0")
        if a.get("interpretation"):
            print(f"  → {a['interpretation']}")

    print(f"\n── 逐条详情 ──")
    for i, d in enumerate(report.details):
        r = d.get("retrieval", {})
        a = d.get("answer_quality", {})
        status = "✅" if (
            r.get("hit_at_3") or a.get("overall_score", 0) > 0.5
        ) else "❌"
        print(f"  {status} [{d.get('category', '')}] {d['query'][:50]}")
        if r:
            print(f"     检索: Hit@3={r.get('hit_at_3')}, MRR={r.get('mrr', 0):.3f}")
        if a:
            print(f"     回答: 关键词={a.get('keyword_coverage', 0):.0%}, "
                  f"引用={a.get('has_citations')}, 综合={a.get('overall_score', 0):.2f}")

    print(f"\n{'=' * 60}")
