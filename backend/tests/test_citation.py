"""
引用解析与校验的单元测试

这组测试守护的是教务场景最核心的承诺：回答必须能落到条款，不能编造出处。
"""
from app.rag.citation import (
    build_citations,
    doc_label,
    extract_citation_indices,
    verify_answer,
)

DOCS = [
    {
        "doc_id": "d1",
        "chunk_id": "c1",
        "content": "必修课考核不及格者，可参加补考；补考仍不及格者须重修。",
        "title": "示范大学本科生学籍管理规定",
        "clause_no": "第六条",
        "page": 3,
        "score": 0.82,
    },
    {
        "doc_id": "d2",
        "chunk_id": "c2",
        "content": "每学期修读学分不超过 30 学分。",
        "title": "示范大学本科生选课管理办法",
        "clause_no": "第二条",
        "page": 1,
        "score": 0.76,
    },
]


class TestExtractCitationIndices:
    def test_single_and_multiple(self):
        assert extract_citation_indices("结论一[1]，结论二[2]。") == [1, 2]

    def test_dedup_keeps_order(self):
        assert extract_citation_indices("[2][1][2]") == [2, 1]

    def test_ignores_year_like_numbers(self):
        assert extract_citation_indices("2024[2024] 年执行") == []

    def test_empty_text(self):
        assert extract_citation_indices("") == []


class TestVerifyAnswer:
    def test_valid_citations_pass(self):
        result = verify_answer("可以参加补考[1]。", DOCS)
        assert result.ok is True
        assert result.cited_indices == [1]

    def test_out_of_range_is_hallucination(self):
        result = verify_answer("某条规定[5]。", DOCS)
        assert result.ok is False
        assert result.invalid_indices == [5]
        assert result.reason == "invalid_citation"

    def test_uncited_answer_fails_when_docs_exist(self):
        result = verify_answer("可以参加补考。", DOCS)
        assert result.ok is False
        assert result.is_uncited is True

    def test_empty_answer_fails(self):
        assert verify_answer("   ", DOCS).ok is False

    def test_no_docs_needs_no_citation(self):
        assert verify_answer("你好，有什么可以帮你？", []).ok is True


class TestBuildCitations:
    def test_only_used_documents_returned(self):
        citations = build_citations("补考[1]，重修[1]。", DOCS)
        assert len(citations) == 1
        assert citations[0]["index"] == 1
        assert citations[0]["clause_no"] == "第六条"
        assert citations[0]["page"] == 3

    def test_out_of_range_ignored(self):
        assert build_citations("引用[9]", DOCS) == []

    def test_no_citation_returns_empty(self):
        assert build_citations("没有引用", DOCS) == []


class TestDocLabel:
    def test_label_contains_title_clause_page(self):
        label = doc_label(DOCS[0], 1)
        assert label.startswith("[1]《示范大学本科生学籍管理规定》")
        assert "第六条" in label
        assert "第 3 页" in label

    def test_label_without_metadata(self):
        assert doc_label({"title": "某通知"}, 2) == "[2]《某通知》"
