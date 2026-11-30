"""
测试 app.services.evaluation_service — RAG 评估体系
覆盖检索指标 + 回答质量 + 批量评估 + 报告生成
"""
import pytest
from app.services.evaluation_service import (
    evaluate_retrieval,
    evaluate_answer_quality,
    summarize_retrieval,
    summarize_answer_quality,
    RetrievalMetrics,
    AnswerQuality,
    EvalReport,
    load_eval_dataset,
    print_eval_report,
    _extract_keywords,
)


class TestRetrievalEvaluation:
    """检索质量评估"""

    def test_hit_at_1_perfect(self):
        """第一个结果就是相关文档"""
        docs = [
            {"content": "iPhone 16 Pro Max 256GB 深空黑色，价格 ¥9,999", "score": 0.95},
            {"content": "其他不相关内容", "score": 0.3},
        ]
        metrics = evaluate_retrieval("iPhone 价格", docs, ["iPhone 16 Pro Max 256GB 深空黑色"])
        assert metrics.hit_at_1 is True
        assert metrics.hit_at_3 is True
        assert metrics.reciprocal_rank == 1.0  # 排名第1，RR=1/1

    def test_hit_at_3(self):
        """相关文档在第3位"""
        docs = [
            {"content": "不相关1", "score": 0.9},
            {"content": "不相关2", "score": 0.8},
            {"content": "iPhone 16 Pro Max 256GB 深空黑色", "score": 0.5},
        ]
        metrics = evaluate_retrieval("iPhone", docs, ["iPhone 16 Pro Max 256GB 深空黑色"])
        assert metrics.hit_at_1 is False
        assert metrics.hit_at_3 is True
        assert metrics.reciprocal_rank == pytest.approx(1.0 / 3)

    def test_no_hit(self):
        """没有检索到相关文档"""
        docs = [
            {"content": "完全不相关的内容", "score": 0.9},
        ]
        metrics = evaluate_retrieval("iPhone", docs, ["iPhone 16 Pro Max"])
        assert metrics.hit_at_1 is False
        assert metrics.hit_at_5 is False
        assert metrics.reciprocal_rank == 0.0

    def test_empty_docs(self):
        """空检索结果"""
        metrics = evaluate_retrieval("查询", [], ["相关标题"])
        assert metrics.hit_at_1 is False

    def test_empty_relevant_titles(self):
        """无标注相关文档"""
        docs = [{"content": "一些内容", "score": 0.9}]
        metrics = evaluate_retrieval("查询", docs, [])
        assert metrics.hit_at_1 is False  # 无法评估

    def test_partial_keyword_match(self):
        """部分关键词匹配即算相关"""
        docs = [
            {"content": "华为 Mate 70 Pro 512GB 雅丹黑，麒麟9100芯片，卫星通信", "score": 0.9},
        ]
        # 相关标题包含 "华为 Mate 70 Pro 512GB 雅丹黑"
        metrics = evaluate_retrieval(
            "华为手机",
            docs,
            ["华为 Mate 70 Pro 512GB 雅丹黑"],
        )
        # 关键词 "华为" "Mate" "70" "Pro" 等应该匹配
        assert metrics.hit_at_1 is True

    def test_recall_at_5(self):
        """Recall@5 计算"""
        docs = [
            {"content": "iPhone 16 Pro Max 256GB 深空黑色，价格 ¥9,999", "score": 0.9},
            {"content": "AirPods Pro 第三代 USB-C版本", "score": 0.7},
            {"content": "不相关内容", "score": 0.3},
        ]
        metrics = evaluate_retrieval("苹果产品", docs, [
            "iPhone 16 Pro Max 256GB 深空黑色",
            "AirPods Pro 第三代 USB-C版本",
        ])
        # 2个相关文档都在 Top-5 中
        assert metrics.recall_at_5 == 1.0

    def test_precision_at_5(self):
        """Precision@5 计算"""
        docs = [
            {"content": "iPhone 16 Pro Max 深空黑色", "score": 0.9},
            {"content": "无关内容A", "score": 0.8},
            {"content": "无关内容B", "score": 0.7},
            {"content": "无关内容C", "score": 0.6},
            {"content": "无关内容D", "score": 0.5},
        ]
        metrics = evaluate_retrieval("iPhone", docs, ["iPhone 16 Pro Max 256GB 深空黑色"])
        assert metrics.precision_at_5 == 0.2  # 1/5


class TestRetrievalSummary:
    """检索指标汇总"""

    def test_summarize_multiple(self):
        metrics_list = [
            RetrievalMetrics("q1", hit_at_1=True, hit_at_3=True, reciprocal_rank=1.0,
                             recall_at_5=1.0, precision_at_5=0.4),
            RetrievalMetrics("q2", hit_at_1=False, hit_at_3=True, reciprocal_rank=0.5,
                             recall_at_5=0.5, precision_at_5=0.2),
        ]
        summary = summarize_retrieval(metrics_list)
        assert summary["total_queries"] == 2
        assert summary["hit_at_1"] == 0.5
        assert summary["hit_at_3"] == 1.0
        assert summary["mrr"] == 0.75
        assert "interpretation" in summary

    def test_summarize_empty(self):
        assert summarize_retrieval([]) == {}


class TestAnswerQuality:
    """回答质量评估"""

    def test_perfect_answer(self):
        """完美回答"""
        quality = evaluate_answer_quality(
            "iPhone 价格",
            "iPhone 16 Pro Max 的价格是 ¥9,999。配备 A18 Pro 芯片和 256GB 存储。",
            expected_keywords=["iPhone", "¥9,999", "256GB"],
            citations=[{"doc_id": "d1"}],
        )
        assert quality.is_non_empty is True
        assert quality.is_reasonable_length is True
        assert quality.keyword_coverage == 1.0  # 全部命中
        assert quality.has_citations is True
        assert quality.overall_score > 0.8

    def test_empty_answer(self):
        """空回答"""
        quality = evaluate_answer_quality("查询", "", ["关键词"])
        assert quality.is_non_empty is False
        assert quality.overall_score < 0.5

    def test_short_answer(self):
        """过短回答"""
        quality = evaluate_answer_quality("查询", "是的")
        assert quality.is_reasonable_length is False

    def test_no_citations(self):
        """无引用的回答"""
        quality = evaluate_answer_quality(
            "查询", "这是一个正常的回答内容，包含足够的信息来回答问题。",
            citations=[],
        )
        assert quality.has_citations is False

    def test_partial_keywords(self):
        """部分关键词覆盖"""
        quality = evaluate_answer_quality(
            "手机推荐",
            "iPhone 16 Pro Max 是一款不错的手机",
            expected_keywords=["iPhone", "¥9,999", "A18 Pro"],
        )
        assert quality.keyword_coverage == pytest.approx(1.0 / 3)  # 只有 iPhone 命中


class TestAnswerQualitySummary:
    """回答质量汇总"""

    def test_summarize(self):
        quality_list = [
            AnswerQuality("q1", keyword_coverage=1.0, has_citations=True,
                          is_non_empty=True, is_reasonable_length=True, overall_score=0.95),
            AnswerQuality("q2", keyword_coverage=0.5, has_citations=False,
                          is_non_empty=True, is_reasonable_length=True, overall_score=0.6),
        ]
        summary = summarize_answer_quality(quality_list)
        assert summary["avg_keyword_coverage"] == 0.75
        assert summary["citation_rate"] == 0.5
        assert "interpretation" in summary


class TestEvalDataset:
    """评估数据集"""

    def test_load_dataset(self):
        """加载默认数据集"""
        dataset = load_eval_dataset()
        assert len(dataset) == 10
        for item in dataset:
            assert "query" in item
            assert "relevant_titles" in item
            assert "expected_keywords" in item
            assert "category" in item

    def test_load_nonexistent(self):
        """加载不存在的数据集"""
        dataset = load_eval_dataset("/nonexistent/path.json")
        assert dataset == []


class TestEvalReport:
    """评估报告"""

    def test_report_creation(self):
        report = EvalReport(
            retrieval={"hit_at_3": 0.8, "mrr": 0.75},
            answer_quality={"avg_overall_score": 0.85},
            details=[],
            total_queries=10,
            passed=8,
        )
        assert report.total_queries == 10
        assert report.passed == 8

    def test_print_report_no_crash(self, capsys):
        """print_eval_report 不应崩溃"""
        report = EvalReport(
            retrieval={"hit_at_3": 0.8, "mrr": 0.75, "interpretation": "良好"},
            answer_quality={"avg_overall_score": 0.85, "interpretation": "优秀"},
            details=[{
                "query": "测试查询",
                "category": "测试",
                "retrieval": {"hit_at_3": True, "mrr": 1.0},
                "answer_quality": {"keyword_coverage": 1.0, "has_citations": True, "overall_score": 0.95},
            }],
            total_queries=1,
            passed=1,
        )
        print_eval_report(report)
        captured = capsys.readouterr()
        assert "RAG 系统评估报告" in captured.out
        assert "✅" in captured.out


class TestKeywordExtraction:
    """关键词提取"""

    def test_extract_from_title(self):
        keywords = _extract_keywords("iPhone 16 Pro Max", min_len=3)
        assert "iPhone" in keywords or "Phone" in keywords
        # 至少有部分关键词被提取
        assert len(keywords) > 0

    def test_extract_chinese(self):
        keywords = _extract_keywords("华为 Mate 70 Pro", min_len=2)
        assert len(keywords) > 0


class TestMetricsDataClass:
    """数据类基础功能"""

    def test_retrieval_metrics_defaults(self):
        m = RetrievalMetrics("test")
        assert m.hit_at_1 is False
        assert m.reciprocal_rank == 0.0

    def test_answer_quality_defaults(self):
        q = AnswerQuality("test")
        assert q.keyword_coverage == 0.0
        assert q.has_citations is False
