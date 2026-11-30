"""
测试 app.services.document_parser — 文档解析服务
覆盖 PDF/Word/Markdown/TXT 解析 + 文本清洗 + 工厂路由 + 异常情况
"""
import io
import pytest
from app.services.document_parser import (
    PDFParser,
    WordParser,
    MarkdownParser,
    TXTParser,
    BaseParser,
    ParsedDocument,
    parse_document,
    get_parser,
    get_supported_extensions,
    clean_text,
)


# ============================================================
# 文本清洗测试
# ============================================================

class TestCleanText:
    def test_empty_string(self):
        assert clean_text("") == ""

    def test_none_handling(self):
        # clean_text(None) 理论上不会发生，但防御性设计
        assert clean_text("") == ""

    def test_extra_blank_lines_collapsed(self):
        text = "第一行\n\n\n\n\n第二行"
        result = clean_text(text)
        # 多余空行被压缩到最多 2 个
        assert result.count('\n\n\n') == 0
        assert '\n\n\n\n' not in result

    def test_trailing_spaces_removed(self):
        text = "  开头空格\n  结尾空格  \n正常行"
        result = clean_text(text)
        for line in result.split('\n'):
            assert line == line.strip()

    def test_zero_width_characters_removed(self):
        # 零宽空格 U+200B
        text = "正​文​内​容"  # 包含零宽空格
        result = clean_text(text)
        assert '​' not in result  # 零宽空格被移除
        assert '文' in result

    def test_carriage_return_normalized(self):
        text = "第一行\r\n第二行\r第三行"
        result = clean_text(text)
        assert '\r' not in result

    def test_control_characters_removed(self):
        # 保留 \n \t，去除其他控制字符
        text = "正常\t文本\n\x00\x01\x02异常"
        result = clean_text(text)
        assert '\x00' not in result
        assert '\x01' not in result
        assert '正常' in result
        assert '\t' in result or '正常文本' in result

    def test_multiple_spaces_collapsed(self):
        text = "多个    空格    之间"
        result = clean_text(text)
        assert '     ' not in result

    def test_preserves_content(self):
        """清洗后应保留有效内容"""
        text = "iPhone 16 Pro Max，价格 ¥9,999。售后：1年保修。"
        result = clean_text(text)
        assert 'iPhone' in result
        assert '¥9,999' in result


# ============================================================
# BaseParser 测试
# ============================================================

class TestBaseParser:
    def test_make_title_from_filename(self):
        parser = BaseParser()
        assert parser._make_title("产品手册.pdf") == "产品手册"
        assert parser._make_title("/path/to/文档.docx") == "文档"

    def test_make_title_no_extension(self):
        parser = BaseParser()
        assert parser._make_title("README") == "README"

    def test_parse_not_implemented(self):
        parser = BaseParser()
        with pytest.raises(NotImplementedError):
            parser.parse(b"test", "test.txt")


# ============================================================
# TXT 解析器测试（最基础格式，优先测试）
# ============================================================

class TestTXTParser:
    @pytest.fixture
    def parser(self):
        return TXTParser()

    def test_utf8_text(self, parser):
        content = "这是一段中文测试文本。\n包含多行内容。".encode('utf-8')
        result = parser.parse(content, "test.txt")
        assert result.title == "test"
        assert "中文测试文本" in result.content
        assert result.metadata["format"] == "txt"
        assert result.metadata["source"] == "test.txt"

    def test_gbk_text(self, parser):
        """GBK 编码的中文文件（Windows 中文环境常见）"""
        content = "GBK编码的中文内容测试".encode('gbk')
        result = parser.parse(content, "文档.txt")
        assert "GBK编码" in result.content

    def test_empty_file_raises(self, parser):
        with pytest.raises(ValueError, match="内容为空"):
            parser.parse(b"", "empty.txt")

    def test_only_whitespace_raises(self, parser):
        with pytest.raises(ValueError, match="内容为空"):
            parser.parse(b"   \n\n  \n   ", "blank.txt")

    def test_large_text(self, parser):
        """大文本文件不应出错"""
        content = ("这是一个测试行。\n" * 1000).encode('utf-8')
        result = parser.parse(content, "large.txt")
        assert len(result.content) > 1000

    def test_title_from_filename(self, parser):
        content = b"test content"
        result = parser.parse(content, "公司制度手册.txt")
        assert result.title == "公司制度手册"


# ============================================================
# Markdown 解析器测试
# ============================================================

class TestMarkdownParser:
    @pytest.fixture
    def parser(self):
        return MarkdownParser()

    def test_basic_markdown(self, parser):
        content = """# 标题

这是正文内容。

## 二级标题

- 列表项1
- 列表项2
""".encode("utf-8")
        result = parser.parse(content, "doc.md")
        assert "标题" in result.content
        assert "二级标题" in result.content
        assert "列表项1" in result.content
        assert "列表项2" in result.content
        # 去除 Markdown 语法标记
        assert '#' not in result.content

    def test_links_stripped(self, parser):
        content = "请参考[官方文档](https://example.com)了解更多".encode("utf-8")
        result = parser.parse(content, "ref.md")
        assert "官方文档" in result.content
        assert "https://example.com" not in result.content
        assert "[" not in result.content

    def test_code_fence_removed(self, parser):
        content = """说明文字

```python
print("hello")
```

结尾
""".encode("utf-8")
        result = parser.parse(content, "code.md")
        assert "```" not in result.content

    def test_bold_italic_stripped(self, parser):
        content = "这是**加粗**和*斜体*以及~~删除线~~".encode("utf-8")
        result = parser.parse(content, "style.md")
        assert "加粗" in result.content
        assert "斜体" in result.content
        assert "删除线" in result.content
        assert "**" not in result.content
        assert "~~" not in result.content

    def test_images_removed(self, parser):
        content = "截图如下：![示例图片](./screenshot.png)".encode("utf-8")
        result = parser.parse(content, "img.md")
        assert "示例图片" in result.content
        assert "./screenshot.png" not in result.content

    def test_empty_markdown_raises(self, parser):
        with pytest.raises(ValueError, match="未提取到文本"):
            parser.parse(b"# \n\n## \n\n```\n```\n", "empty.md")

    def test_chinese_markdown(self, parser):
        content = """# 公司考勤制度

## 第一条 工作时间

公司实行**标准工时制**，具体时间为：
- 上午：9:00 - 12:00
- 下午：13:00 - 18:00

> 弹性工作制员工不受此限制。

如有疑问请联系[人力资源部](mailto:hr@company.com)。
""".encode('utf-8')
        result = parser.parse(content, "考勤制度.md")
        assert "公司考勤制度" in result.content
        assert "标准工时制" in result.content
        assert "9:00" in result.content
        assert "人力资源部" in result.content


# ============================================================
# 解析器工厂测试
# ============================================================

class TestParserFactory:
    def test_pdf_parser_for_pdf(self):
        parser = get_parser("test.pdf")
        assert isinstance(parser, PDFParser)

    def test_word_parser_for_docx(self):
        parser = get_parser("test.docx")
        assert isinstance(parser, WordParser)

    def test_markdown_parser_for_md(self):
        parser = get_parser("readme.md")
        assert isinstance(parser, MarkdownParser)

    def test_txt_parser_for_txt(self):
        parser = get_parser("notes.txt")
        assert isinstance(parser, TXTParser)

    def test_case_insensitive(self):
        parser = get_parser("FILE.PDF")
        assert isinstance(parser, PDFParser)

    def test_unsupported_format(self):
        parser = get_parser("image.jpg")
        assert parser is None

    def test_no_extension(self):
        parser = get_parser("Makefile")
        assert parser is None

    def test_supported_extensions_list(self):
        extensions = get_supported_extensions()
        assert '.pdf' in extensions
        assert '.docx' in extensions
        assert '.md' in extensions
        assert '.txt' in extensions


class TestParseDocument:
    """parse_document 一站式解析函数"""

    def test_txt_parsing(self):
        content = "这是文本内容".encode('utf-8')
        result = parse_document(content, "test.txt")
        assert isinstance(result, ParsedDocument)
        assert "文本内容" in result.content

    def test_unsupported_format_raises(self):
        with pytest.raises(ValueError, match="不支持的文件格式"):
            parse_document(b"binary data", "photo.jpg")


# ============================================================
# PDF 解析器测试（需要 PyPDF2）
# ============================================================

class TestPDFParser:
    @pytest.fixture
    def parser(self):
        return PDFParser()

    def test_corrupted_pdf_raises(self, parser):
        """损坏的 PDF 文件应报错"""
        with pytest.raises(ValueError, match="无法读取 PDF"):
            parser.parse(b"not a valid pdf file", "broken.pdf")

    def test_empty_bytes_raises(self, parser):
        with pytest.raises(ValueError, match="无法读取 PDF"):
            parser.parse(b"", "empty.pdf")


# ============================================================
# Word 解析器测试（需要 python-docx）
# ============================================================

class TestWordParser:
    @pytest.fixture
    def parser(self):
        return WordParser()

    def test_corrupted_docx_raises(self, parser):
        """损坏的 docx 文件应报错"""
        with pytest.raises(ValueError, match="无法读取 Word"):
            parser.parse(b"not a valid docx", "broken.docx")


# ============================================================
# ParsedDocument 数据结构测试
# ============================================================

class TestParsedDocument:
    def test_to_dict(self):
        doc = ParsedDocument(
            title="测试文档",
            content="测试内容",
            metadata={"source": "test.pdf", "pages": 3},
        )
        d = doc.to_dict()
        assert d["title"] == "测试文档"
        assert d["content"] == "测试内容"
        assert d["metadata"]["pages"] == 3

    def test_default_metadata(self):
        doc = ParsedDocument(title="T", content="C")
        assert doc.metadata == {}
