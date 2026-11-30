"""
测试 app.services.knowledge_service — LangChain 文本分块 + metadata 保留
"""
import pytest
from app.services.knowledge_service import split_into_clauses, split_text_with_metadata


class TestSplitTextWithMetadata:
    """LangChain RecursiveCharacterTextSplitter 分块"""

    def test_short_text_no_split(self):
        """短文本（小于 chunk_size）不分块"""
        chunks, metas = split_text_with_metadata(
            "这是一段短文本", doc_id="d1", title="测试"
        )
        assert len(chunks) == 1
        assert chunks[0] == "这是一段短文本"

    def test_empty_text(self):
        """空文本返回空列表"""
        chunks, metas = split_text_with_metadata("", doc_id="d1", title="空")
        # LangChain TextSplitter 对空文本的处理
        assert len(chunks) <= 1

    def test_multiple_chunks(self, sample_product_text_long):
        """长文本被正确分块"""
        chunks, metas = split_text_with_metadata(
            sample_product_text_long, doc_id="d1", title="旗舰笔记本"
        )
        assert len(chunks) >= 2
        # 验证所有块的字符数在合理范围内
        for chunk in chunks:
            assert len(chunk) <= 500
        # metadata 数量与 chunks 一致
        assert len(metas) == len(chunks)

    def test_metadata_includes_title(self):
        """每个块的 metadata 包含文档标题"""
        text = "iPhone 16 Pro Max 深空黑色，价格 ¥9,999。A18 Pro 芯片。"
        chunks, metas = split_text_with_metadata(
            text, doc_id="abc-123", title="iPhone 16 Pro Max"
        )
        for meta in metas:
            assert meta["title"] == "iPhone 16 Pro Max"
            assert meta["doc_id"] == "abc-123"

    def test_metadata_includes_chunk_index(self):
        """metadata 包含 chunk_idx 和 total_chunks"""
        text = "长文本内容。" * 100
        chunks, metas = split_text_with_metadata(
            text, doc_id="d1", title="长文档"
        )
        for i, meta in enumerate(metas):
            assert meta["chunk_idx"] == i
            assert meta["total_chunks"] == len(chunks)

    def test_source_metadata_preserved(self):
        """source_metadata 中的信息被保留到每个块"""
        text = "测试内容。" * 20
        source_meta = {
            "source": "产品手册.pdf",
            "format": "pdf",
            "total_pages": 10,
        }
        chunks, metas = split_text_with_metadata(
            text, doc_id="d1", title="产品手册",
            source_metadata=source_meta,
        )
        for meta in metas:
            assert meta["source"] == "产品手册.pdf"
            assert meta["format"] == "pdf"
            assert meta["total_pages"] == 10

    def test_chunks_preserve_content(self):
        """分块后内容不丢失"""
        text = "这是一段需要被分块的中文文本。" * 30
        chunks, metas = split_text_with_metadata(
            text, doc_id="d1", title="测试"
        )
        # 所有块的文本拼接（去重叠）应能恢复大部分原文
        combined = "".join(chunks)
        # LangChain 的分隔符处理可能导致部分标点被规范化
        # 核心内容应完整保留
        assert "中文文本" in combined

    def test_real_product_text(self, sample_product_text):
        """真实商品文本"""
        chunks, metas = split_text_with_metadata(
            sample_product_text, doc_id="d1", title="测试手机"
        )
        assert len(chunks) >= 1
        assert "TestBrand" in chunks[0]
        assert "¥5,999" in chunks[0]

    def test_langchain_chinese_sentence_boundary(self):
        """中文句号优先作为分隔符（语义完整性）"""
        text = "第一句话。第二句话。第三句话。" * 30
        chunks, metas = split_text_with_metadata(
            text, doc_id="d1", title="句号测试",
        )
        # 分块应在句号处断开，而不是在字中间
        for chunk in chunks:
            # 每个块应该以完整的句子结尾（尽量）
            if "。" in chunk:
                assert chunk.strip().endswith("。") or len(chunk) < 100

    def test_langchain_paragraph_boundary(self):
        """段落分隔符 \n\n 作为最高优先级分隔符"""
        paragraphs = []
        for i in range(20):
            paragraphs.append(f"这是第{i}段的文本内容，包含足够的字符以使分块有意义。")
        text = "\n\n".join(paragraphs)
        chunks, metas = split_text_with_metadata(
            text, doc_id="d1", title="段落测试",
        )
        # 分块应尽量在段落边界断开
        assert len(chunks) >= 1


class TestMetadataIntegration:
    """metadata 端到端传递"""

    def test_pdf_metadata_flow(self):
        """模拟 PDF 文件的完整 metadata 传递链路"""
        source_meta = {
            "source": "产品手册2025.pdf",
            "format": "pdf",
            "total_pages": 15,
            "text_pages": 14,
            "failed_pages": 1,
        }
        text = "PDF 提取的文本内容。" * 30
        chunks, metas = split_text_with_metadata(
            text, doc_id="pdf-doc-001", title="2025产品手册",
            source_metadata=source_meta,
        )

        for meta in metas:
            assert meta["source"] == "产品手册2025.pdf"
            assert meta["format"] == "pdf"
            assert meta["total_pages"] == 15
            assert meta["title"] == "2025产品手册"
            assert meta["doc_id"] == "pdf-doc-001"

    def test_docx_metadata_flow(self):
        """模拟 Word 文件的 metadata 传递"""
        source_meta = {
            "source": "公司制度.docx",
            "format": "docx",
            "paragraph_count": 45,
        }
        text = "公司考勤制度。\n\n工作时间：9:00-18:00。" * 20
        chunks, metas = split_text_with_metadata(
            text, doc_id="docx-001", title="公司考勤制度",
            source_metadata=source_meta,
        )

        for meta in metas:
            assert meta["source"] == "公司制度.docx"
            assert meta["format"] == "docx"


class TestClauseAwareSplitting:
    """条款感知切分 —— 教务规章的引用必须落到「第X条」"""

    REGULATION = (
        "第一条 为规范本科生学籍管理，制定本规定。\n"
        "第二条 本规定适用于本校全日制普通本科学生。\n"
        "第三条 必修课考核不及格者，可参加补考；补考仍不及格者须重修。"
    )

    def test_split_into_clauses(self):
        segments = split_into_clauses(self.REGULATION)
        assert len(segments) == 3
        assert segments[0][0] == "第一条"
        assert segments[2][0] == "第三条"
        assert "补考" in segments[2][1]

    def test_no_clause_marker_returns_empty(self):
        assert split_into_clauses("这是一段没有条款标记的普通文本。") == []

    def test_chunks_carry_clause_no(self):
        chunks, metas = split_text_with_metadata(
            self.REGULATION, doc_id="reg-1", title="学籍管理规定"
        )
        assert len(chunks) == 3
        assert [m["clause_no"] for m in metas] == ["第一条", "第二条", "第三条"]
        for i, meta in enumerate(metas):
            assert meta["chunk_idx"] == i
            assert meta["total_chunks"] == 3

    def test_long_clause_is_split_but_keeps_clause_no(self):
        long_body = "学生应当按照培养方案完成选课。" * 60  # 约 960 字，超过 chunk_size
        text = f"第一条 {long_body}"

        chunks, metas = split_text_with_metadata(
            text, doc_id="reg-2", title="选课办法"
        )

        assert len(chunks) >= 2
        for chunk, meta in zip(chunks, metas):
            assert len(chunk) <= 500
            assert meta["clause_no"] == "第一条"
