"""
统一文档解析服务 — 支持 PDF / Word / Markdown / TXT

设计原则：
- 统一接口：所有格式返回标准 dict {"title", "content", "metadata"}
- 格式检测：根据文件扩展名自动路由到对应解析器
- 独立可测：每个解析器不依赖 HTTP 请求，可独立单元测试
- 优雅降级：解析失败返回明确错误，不崩溃

为什么不自带 LangChain Document Loader？
- 分离「加载」与「分块」：加载后可以先清洗再分块
- 错误粒度更细：100 页 PDF 第 50 页异常不影响前 49 页
- 可解释：面试时能说清楚每个格式的解析原理
"""

import io
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ============================================================
# 公共数据结构
# ============================================================

class ParsedDocument:
    """解析后的标准文档对象"""

    def __init__(self, title: str, content: str, metadata: dict = None):
        self.title = title
        self.content = content
        self.metadata = metadata or {}

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "content": self.content,
            "metadata": self.metadata,
        }


# ============================================================
# 文本清洗
# ============================================================

def clean_text(text: str) -> str:
    """
    清洗解析后的原始文本

    处理内容：
    1. 移除多余空行（3 个以上连续换行 → 2 个）
    2. 移除行首行尾多余空格
    3. 统一全角/半角标点（部分处理）
    4. 过滤零宽字符和控制字符（保留常用换行/制表）
    5. 合并被换行打断的短行（PDF 常见问题）
    """
    if not text:
        return ""

    # 1. 过滤不可见控制字符（保留 \n \t）
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', text)

    # 2. 零宽字符
    text = re.sub(r'[​‌‍‎‏﻿]', '', text)

    # 3. 统一换行符
    text = text.replace('\r\n', '\n').replace('\r', '\n')

    # 4. 行内多余空格（保留缩进）
    lines = text.split('\n')
    cleaned_lines = []
    for line in lines:
        # 去掉行首尾空白但保留有意义的内容
        stripped = line.strip()
        # 合并行内连续空格
        stripped = re.sub(r' {2,}', ' ', stripped)
        cleaned_lines.append(stripped)

    # 5. 合并被 PDF 换行打断的短行（连续非空行且以非标点结尾 → 合并）
    merged = []
    buffer = ""
    for line in cleaned_lines:
        if not line:
            # 空行：flush buffer
            if buffer:
                merged.append(buffer)
                buffer = ""
            merged.append("")
        elif len(line) < 40 and not line.endswith(('。', '.', '！', '？', '?', '!', '：', ':', '）', ')', '】', ']')):
            # 短行且不是完整句子结尾 → 可能是被截断的续行
            if buffer:
                buffer += line
            else:
                buffer = line
        else:
            if buffer:
                buffer += line
                merged.append(buffer)
                buffer = ""
            else:
                merged.append(line)
    if buffer:
        merged.append(buffer)

    # 6. 去多余空行（3+ → 2）
    result_lines = []
    empty_count = 0
    for line in merged:
        if not line:
            empty_count += 1
            if empty_count <= 1:
                result_lines.append(line)
        else:
            empty_count = 0
            result_lines.append(line)

    return '\n'.join(result_lines)


# ============================================================
# 解析器基类
# ============================================================

class BaseParser:
    """所有解析器的基类，定义统一接口"""

    # 子类覆盖：支持的文件扩展名
    extensions: list[str] = []

    def parse(self, file_bytes: bytes, filename: str) -> ParsedDocument:
        """
        解析文件字节流，返回标准文档对象

        Args:
            file_bytes: 文件的原始字节
            filename: 原始文件名（用于提取标题和判断类型）

        Returns:
            ParsedDocument 对象

        Raises:
            ValueError: 文件格式错误或无法解析
        """
        raise NotImplementedError

    def _make_title(self, filename: str) -> str:
        """从文件名生成文档标题（去扩展名）"""
        import os
        name = os.path.splitext(os.path.basename(filename))[0]
        return name or "未命名文档"


# ============================================================
# PDF 解析器
# ============================================================

class PDFParser(BaseParser):
    """
    PDF 文本提取

    技术选型：PyPDF2（纯 Python，无需系统依赖）
    备选方案：pdfplumber（表格提取更优，但依赖更重）
    """

    extensions = ['.pdf']

    def parse(self, file_bytes: bytes, filename: str) -> ParsedDocument:
        try:
            from PyPDF2 import PdfReader
        except ImportError:
            raise ImportError(
                "PDF 解析需要 PyPDF2 库。请运行: pip install PyPDF2"
            )

        # PyPDF2 接受文件路径或 file-like 对象
        pdf_file = io.BytesIO(file_bytes)
        title = self._make_title(filename)

        try:
            reader = PdfReader(pdf_file)
        except Exception as e:
            raise ValueError(f"无法读取 PDF 文件（文件可能已损坏或加密）: {e}")

        if len(reader.pages) == 0:
            raise ValueError("PDF 文件不包含任何页面")

        pages_text = []
        total_pages = len(reader.pages)
        failed_pages = 0

        for i, page in enumerate(reader.pages):
            try:
                text = page.extract_text()
                if text and text.strip():
                    pages_text.append(text)
                else:
                    failed_pages += 1
                    logger.debug(f"PDF 第 {i+1} 页无文本内容（可能是扫描件或图片）")
            except Exception as e:
                failed_pages += 1
                logger.warning(f"PDF 第 {i+1} 页解析失败: {e}")

        if not pages_text:
            raise ValueError(
                f"PDF 所有页面都无法提取文本（共 {total_pages} 页）。"
                "可能是扫描版 PDF，建议使用 OCR 工具预处理。"
            )

        full_text = '\n'.join(pages_text)
        cleaned = clean_text(full_text)

        return ParsedDocument(
            title=title,
            content=cleaned,
            metadata={
                "source": filename,
                "format": "pdf",
                "total_pages": total_pages,
                "text_pages": total_pages - failed_pages,
                "failed_pages": failed_pages,
            },
        )


# ============================================================
# Word (.docx) 解析器
# ============================================================

class WordParser(BaseParser):
    """
    .docx 文档文本提取

    技术选型：python-docx（纯 Python，只支持 .docx 格式）
    不支持旧 .doc 格式（那是二进制格式，需要 LibreOffice 转换）
    """

    extensions = ['.docx']

    def parse(self, file_bytes: bytes, filename: str) -> ParsedDocument:
        try:
            from docx import Document
        except ImportError:
            raise ImportError(
                "Word 解析需要 python-docx 库。请运行: pip install python-docx"
            )

        docx_file = io.BytesIO(file_bytes)
        title = self._make_title(filename)

        try:
            doc = Document(docx_file)
        except Exception as e:
            raise ValueError(f"无法读取 Word 文件（文件可能已损坏）: {e}")

        paragraphs = []
        empty_count = 0

        for para in doc.paragraphs:
            text = para.text.strip() if para.text else ""
            if text:
                # 检查是否是标题样式
                if para.style and para.style.name and 'Heading' in para.style.name:
                    if paragraphs:
                        paragraphs.append('')  # 标题前加空行
                paragraphs.append(text)
                empty_count = 0
            else:
                empty_count += 1
                # 只保留一个连续空行作为段落分隔
                if empty_count == 1:
                    paragraphs.append('')

        # 也提取表格中的文本
        for table in doc.tables:
            paragraphs.append('')  # 表格前空行
            for row in table.rows:
                row_text = ' | '.join(
                    cell.text.strip() for cell in row.cells if cell.text.strip()
                )
                if row_text:
                    paragraphs.append(row_text)

        if not paragraphs:
            raise ValueError("Word 文档中未提取到文本内容")

        full_text = '\n'.join(paragraphs)
        cleaned = clean_text(full_text)

        return ParsedDocument(
            title=title,
            content=cleaned,
            metadata={
                "source": filename,
                "format": "docx",
                "paragraph_count": len(doc.paragraphs),
                "table_count": len(doc.tables),
            },
        )


# ============================================================
# Markdown 解析器
# ============================================================

class MarkdownParser(BaseParser):
    """
    Markdown 文件文本提取

    策略：保留原始文本，轻度清洗 Markdown 语法标记
    - 去除代码块标记（```）
    - 去除标题标记（### → 保留标题文本）
    - 去除链接语法（[text](url) → text）
    - 保留列表项内容
    """

    extensions = ['.md', '.markdown']

    # 需要去除的纯标记行
    MARKER_LINES = re.compile(r'^[=\-*_]{3,}$')  # 水平线
    CODE_FENCE = re.compile(r'^```')

    def parse(self, file_bytes: bytes, filename: str) -> ParsedDocument:
        title = self._make_title(filename)

        # 尝试 UTF-8 解码，失败则用 GBK（中文 Windows 常见）
        try:
            raw_text = file_bytes.decode('utf-8')
        except UnicodeDecodeError:
            try:
                raw_text = file_bytes.decode('gbk')
            except UnicodeDecodeError:
                raw_text = file_bytes.decode('utf-8', errors='replace')

        lines = raw_text.split('\n')
        cleaned_lines = []

        for line in lines:
            # 去除代码块标记行
            if self.CODE_FENCE.match(line.strip()):
                continue

            # 去除纯标记的水平线
            stripped = line.strip()
            if self.MARKER_LINES.match(stripped):
                continue

            # 去除标题标记符号，保留文本（在原始行上匹配，
            # 避免 strip 去掉 "# " 尾部空格后无法识别空标题行）
            # ## 标题 → 标题
            heading_match = re.match(r'^\s*#{1,6}\s+', line)
            if heading_match:
                stripped = line[heading_match.end():].strip()
                if stripped or (cleaned_lines and cleaned_lines[-1] != ''):
                    cleaned_lines.append(stripped)
                continue

            # 去除链接语法 [text](url) → text
            stripped = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', stripped)

            # 去除图片语法 ![alt](url) → alt
            stripped = re.sub(r'!\[([^\]]*)\]\([^)]+\)', r'\1', stripped)

            # 去除行内代码标记 `code`
            stripped = re.sub(r'`([^`]+)`', r'\1', stripped)

            # 去除加粗/斜体标记 **text** *text* ~~text~~
            stripped = re.sub(r'\*\*([^*]+)\*\*', r'\1', stripped)
            stripped = re.sub(r'\*([^*]+)\*', r'\1', stripped)
            stripped = re.sub(r'~~([^~]+)~~', r'\1', stripped)

            # 去除 HTML 标签
            stripped = re.sub(r'<[^>]+>', '', stripped)

            # 列表项保留文本
            list_match = re.match(r'^[\s]*[-*+]\s+', stripped)
            if list_match:
                stripped = stripped[list_match.end():]

            # 有序列表
            ol_match = re.match(r'^[\s]*\d+\.\s+', stripped)
            if ol_match:
                stripped = stripped[ol_match.end():]

            # 引用标记
            if stripped.startswith('> '):
                stripped = stripped[2:]

            if stripped or (cleaned_lines and cleaned_lines[-1] != ''):
                cleaned_lines.append(stripped)

        content = clean_text('\n'.join(cleaned_lines))

        if not content.strip():
            raise ValueError("Markdown 文件中未提取到文本内容")

        return ParsedDocument(
            title=title,
            content=content,
            metadata={
                "source": filename,
                "format": "markdown",
                "original_lines": len(lines),
            },
        )


# ============================================================
# TXT 解析器
# ============================================================

class TXTParser(BaseParser):
    """纯文本文件解析（带编码检测）"""

    extensions = ['.txt', '.text', '.log', '.csv']

    def parse(self, file_bytes: bytes, filename: str) -> ParsedDocument:
        title = self._make_title(filename)

        # 编码检测链
        raw_text = None
        for encoding in ['utf-8', 'gbk', 'gb2312', 'gb18030', 'latin-1']:
            try:
                raw_text = file_bytes.decode(encoding)
                break
            except (UnicodeDecodeError, LookupError):
                continue

        if raw_text is None:
            raw_text = file_bytes.decode('utf-8', errors='replace')

        cleaned = clean_text(raw_text)

        if not cleaned.strip():
            raise ValueError("文本文件内容为空")

        return ParsedDocument(
            title=title,
            content=cleaned,
            metadata={
                "source": filename,
                "format": "txt",
            },
        )


# ============================================================
# 解析器工厂
# ============================================================

# 注册所有解析器
_PARSERS: list[BaseParser] = [
    PDFParser(),
    WordParser(),
    MarkdownParser(),
    TXTParser(),
]

# 扩展名 → 解析器 快速查找表
_EXTENSION_MAP: dict[str, BaseParser] = {}
for parser in _PARSERS:
    for ext in parser.extensions:
        _EXTENSION_MAP[ext] = parser


def get_parser(filename: str) -> Optional[BaseParser]:
    """根据文件名返回对应的解析器"""
    import os
    ext = os.path.splitext(filename)[1].lower()
    return _EXTENSION_MAP.get(ext)


def parse_document(file_bytes: bytes, filename: str) -> ParsedDocument:
    """
    自动检测文件类型并解析

    Args:
        file_bytes: 文件原始字节
        filename: 原始文件名

    Returns:
        ParsedDocument 对象

    Raises:
        ValueError: 不支持的文件格式或解析失败
    """
    parser = get_parser(filename)
    if parser is None:
        ext = filename.rsplit('.', 1)[-1] if '.' in filename else '未知'
        supported = sorted(set(
            ext for p in _PARSERS for ext in p.extensions
        ))
        raise ValueError(
            f"不支持的文件格式: .{ext}。"
            f"当前支持: {', '.join(supported)}"
        )

    return parser.parse(file_bytes, filename)


def get_supported_extensions() -> list[str]:
    """返回所有支持的文件扩展名"""
    return sorted(_EXTENSION_MAP.keys())
