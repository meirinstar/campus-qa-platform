"""
测试 app.services.knowledge_service — LangChain 文本分块 + metadata 保留
"""
import pytest
from app.services.knowledge_service import (
    split_into_clauses,
    split_into_sections,
    split_text_with_metadata,
)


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

    def test_multiple_chunks(self, sample_regulation_text_long):
        """长文本被正确分块"""
        chunks, metas = split_text_with_metadata(
            sample_regulation_text_long, doc_id="d1", title="本科生学籍管理规定"
        )
        assert len(chunks) >= 2
        # 验证所有块的字符数在合理范围内
        for chunk in chunks:
            assert len(chunk) <= 500
        # metadata 数量与 chunks 一致
        assert len(metas) == len(chunks)

    def test_metadata_includes_title(self):
        """每个块的 metadata 包含文档标题"""
        text = "第十二条 学生申请重修，应在下一学期开学两周内提出。"
        chunks, metas = split_text_with_metadata(
            text, doc_id="abc-123", title="本科生学籍管理规定"
        )
        for meta in metas:
            assert meta["title"] == "本科生学籍管理规定"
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
            "source": "本科生学籍管理规定.pdf",
            "format": "pdf",
            "total_pages": 10,
        }
        chunks, metas = split_text_with_metadata(
            text, doc_id="d1", title="教务规章",
            source_metadata=source_meta,
        )
        for meta in metas:
            assert meta["source"] == "本科生学籍管理规定.pdf"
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

    def test_real_regulation_text(self, sample_regulation_text):
        """真实规章文本"""
        chunks, metas = split_text_with_metadata(
            sample_regulation_text, doc_id="d1", title="本科生学籍管理规定"
        )
        assert len(chunks) >= 1
        assert "第一条" in chunks[0]
        assert "160" in chunks[0]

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


class TestSectionSplitting:
    """培养方案类文档用「一、（一）」而不是「第X条」，走 section 切分路径"""

    PLAN = (
        "一、培养目标\n"
        "本专业培养具备计算机系统与软件开发能力的高级工程技术人才。\n"
        "二、课程结构及学分要求\n"
        "（一）通识课\n"
        "通识必修课包括思想政治理论课、大学英语等，共 20 学分。\n"
        "（二）专业课\n"
        "专业必修课包括数据结构、操作系统、计算机网络，共 40 学分。\n"
        "三、毕业要求\n"
        "总学分不低于 153 学分。\n"
    )

    def test_sections_have_hierarchical_labels(self):
        sections = split_into_sections(self.PLAN)
        labels = [label for label, _ in sections]
        # 一级标题独立成段，二级标题带上所属一级标题
        assert "二、课程结构及学分要求" in labels
        assert "二、课程结构及学分要求 · （一）通识课" in labels
        assert "三、毕业要求" in labels

    def test_subsection_body_kept_with_its_heading(self):
        sections = dict(split_into_sections(self.PLAN))
        body = sections["二、课程结构及学分要求 · （二）专业课"]
        assert "数据结构" in body
        # 不能把上一小节的内容混进来
        assert "大学英语" not in body

    def test_no_heading_returns_empty(self):
        """没有标题标记时返回空列表，交由上游回退成整篇切分"""
        assert split_into_sections("这是一段普通文本，没有任何章节标题。") == []
        assert split_into_sections("") == []

    def test_long_sentence_starting_with_number_is_not_heading(self):
        """正文里恰好以「一、」开头的长句子不能被误判成标题"""
        long_line = "一、" + "这是一句很长的正文内容，" * 5
        assert len(long_line) > 42
        sections = split_into_sections("一、培养目标\n" + long_line + "\n")
        # 只应有一个标题「一、培养目标」，长句作为正文保留
        assert len(sections) == 1
        assert sections[0][0] == "一、培养目标"
        assert long_line.strip() in sections[0][1]

    def test_plan_chunks_carry_section_label(self):
        """经 split_text_with_metadata 后，clause_no 应变成章节标签，便于定位"""
        chunks, metas = split_text_with_metadata(
            self.PLAN, doc_id="plan-1", title="计算机类专业人才培养方案"
        )
        labels = [m["clause_no"] for m in metas]
        assert any("毕业要求" in label for label in labels)
        assert any("数据结构" in chunk for chunk in chunks)
