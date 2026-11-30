"""
引用解析与校验 —— 让"可追责"变成可验证的代码

背景：教务问答答错代价高，回答必须能落到具体条款。仅靠 prompt 要求模型"别编"
是不可验证的，所以这里做三件事：

1. extract_citation_indices：从答案中抽取 [n] 编号
2. verify_answer：校验编号是否落在本次检索到的文档范围内、是否形同虚设（一个都没标）
3. build_citations：只返回答案真正引用过的文档，而不是把检索结果全量当"来源"

三个函数都是纯函数，不依赖 LLM / 数据库，可直接单元测试。
"""
import re
from dataclasses import dataclass, field

# [1] [12] 这种形式；限制 1-2 位数字，避免把 [2024] 之类的年份误判为引用
_CITATION_RE = re.compile(r"\[(\d{1,2})\]")


def extract_citation_indices(text: str) -> list[int]:
    """按出现顺序抽取引用编号并去重"""
    if not text:
        return []
    seen: list[int] = []
    for m in _CITATION_RE.finditer(text):
        n = int(m.group(1))
        if n not in seen:
            seen.append(n)
    return seen


@dataclass
class VerificationResult:
    """引用校验结果"""

    ok: bool
    cited_indices: list[int] = field(default_factory=list)
    invalid_indices: list[int] = field(default_factory=list)
    reason: str = ""

    @property
    def is_uncited(self) -> bool:
        return self.reason == "uncited"


def verify_answer(answer: str, docs: list[dict]) -> VerificationResult:
    """
    校验答案引用是否合法

    规则：
    - 答案为空 → 不通过
    - 存在越界编号（如只有 3 篇资料却引用 [5]）→ 不通过，判定为幻觉
    - 有资料但一个编号都没有 → 不通过（教务场景要求可追责）
    - 无资料时（闲聊/拒答）不做引用要求
    """
    if not answer or not answer.strip():
        return VerificationResult(ok=False, reason="empty")

    cited = extract_citation_indices(answer)
    max_n = len(docs)

    invalid = [n for n in cited if n < 1 or n > max_n]
    if invalid:
        return VerificationResult(
            ok=False,
            cited_indices=cited,
            invalid_indices=invalid,
            reason="invalid_citation",
        )

    if docs and not cited:
        return VerificationResult(ok=False, cited_indices=[], reason="uncited")

    return VerificationResult(ok=True, cited_indices=cited, reason="ok")


def build_citations(answer: str, docs: list[dict]) -> list[dict]:
    """
    只为答案真正引用过的文档生成引用条目

    返回的每一条都带条款号与页码（若知识块带这些元数据），前端可直接展示
    "《XX 规定》第十二条（第 3 页）"。
    """
    if not answer or not docs:
        return []

    citations = []
    for n in extract_citation_indices(answer):
        if n < 1 or n > len(docs):
            continue
        doc = docs[n - 1]
        citations.append(
            {
                "index": n,
                "doc_id": doc.get("doc_id", ""),
                "chunk_id": doc.get("chunk_id", ""),
                "title": doc.get("title", ""),
                "clause_no": doc.get("clause_no", ""),
                "page": doc.get("page"),
                "snippet": (doc.get("content", "") or "")[:200],
                "score": doc.get("score", 0.0),
            }
        )
    return citations


def doc_label(doc: dict, index: int) -> str:
    """
    生成喂给 LLM 的参考资料标签

    例：[1]《XX大学本科生学籍管理规定》第十二条（第 3 页）
    标签本身就是模型能直接复用的引用素材，比只给序号更容易让它标对。
    """
    title = doc.get("title") or "未命名文档"
    clause = doc.get("clause_no") or ""
    page = doc.get("page")
    parts = [f"[{index}]《{title}》"]
    if clause:
        parts.append(clause)
    if page:
        parts.append(f"（第 {page} 页）")
    return "".join(parts)
