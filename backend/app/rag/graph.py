"""
LangGraph 教务问答管线

结构（教务场景改造后）：
- 检索图 evidence_graph：analyze → route → (闲聊 | retrieve → grade → rewrite 循环) → 证据就绪
- 生成阶段：由 run_rag 直接透传 LLM token，实现真流式（首字延迟不再等于整段生成时间）
- 完整图 full_graph：保留一次性生成 + 引用校验的路径，供评估脚本/批量任务复用

为什么拆成两段：
LangGraph 的节点无法把 token 直接 yield 给调用方。若在节点内生成完再"逐字回放"，
首字延迟就等于整段生成时间（原实现的缺陷）。因此把"决策+检索"交给状态图，
"生成"交给 async generator 透传，两者职责清晰，且引用校验可以在流式过程中增量进行。
"""
from typing import TypedDict, AsyncIterator
import logging

from langgraph.graph import StateGraph, END

from app.rag import prompts
from app.rag.citation import build_citations, extract_citation_indices, verify_answer
from app.rag.generator import get_generator
from app.rag.reranker import RerankerService
from app.rag.retriever import retriever
from app.rag.router import QuestionRouter
from app.services.memory_service import get_memory

logger = logging.getLogger(__name__)

reranker = RerankerService()
generator = get_generator()
router = QuestionRouter(use_llm=True)
memory = get_memory()

# 重排后的最低相关性阈值。
# 实测标定（2026-12，5 份文档 / 130 chunks，9 个相关 + 7 个无关问题）：
#   相关政策问题 top1 落在 0.147 ~ 0.697；
#   完全无关问题（食堂/天气/写诗/地铁）落在 0.029 ~ 0.134。
# 0.1 正好切在两簇之间，且给最弱的相关问题（0.147）留了余量。
#
# 注意：这个值的有效性依赖 reranker 的分数尺度，早期 exact_bonus 给所有文档
# 白送 0.2 底分时，无关问题也有 0.207，阈值形同虚设。改 reranker 公式后必须重测。
MIN_RELEVANCE = 0.1


class RAGState(TypedDict, total=False):
    question: str
    chat_history: list
    documents: list
    filtered_docs: list
    generation: str
    citations: list
    retry_count: int
    analysis: str
    intent: str            # "search" | "query" | "chat"
    user_id: str           # 个人数据查询需要知道是谁
    filters: dict          # 检索过滤条件（如年级、文档类型）
    verified: bool         # 引用是否通过校验
    refusal_reason: str    # 拒答原因，便于日志与评估


# ============================================================
# 基础节点
# ============================================================

def analyze_question(state: RAGState) -> RAGState:
    """节点1：问题分析 —— 提取特征，供后续节点参考"""
    question = state["question"]
    has_question_mark = "?" in question or "？" in question
    length = len(question)

    if length < 5:
        analysis = "简短输入"
    elif has_question_mark and length > 10:
        analysis = "具体问题"
    else:
        analysis = f"一般咨询: {question[:80]}"

    return {**state, "analysis": analysis}


async def route_question(state: RAGState) -> RAGState:
    """节点2：意图路由 —— search 走检索，chat 走闲聊"""
    intent = await router.route(state["question"])
    return {**state, "intent": intent.value}


def route_decision(state: RAGState) -> str:
    """路由分流：闲聊 / 个人数据 / 知识库检索"""
    intent = state.get("intent")
    if intent == "chat":
        return "direct_chat"
    if intent == "query":
        return "personal_data"  # 不检索，交给 run_rag 查库
    return "retrieve"


async def direct_chat(state: RAGState) -> RAGState:
    """闲聊分支：不检索，直接对话"""
    answer = ""
    try:
        async for token in generator.stream_chat(
            state["question"], state.get("chat_history", [])
        ):
            answer += token
    except Exception:
        answer = prompts.notice_llm_error()

    return {**state, "generation": answer, "citations": [], "verified": True}


def retrieve_docs(state: RAGState) -> RAGState:
    """节点3：混合检索 —— 向量 + BM25，可选元数据过滤"""
    docs = retriever.search(
        state["question"], top_k=10, filters=state.get("filters")
    )
    return {**state, "documents": docs}


def grade_documents(state: RAGState) -> RAGState:
    """节点4：重排序 + 低分过滤"""
    docs = state.get("documents", [])
    if not docs:
        return {**state, "filtered_docs": []}

    reranked = reranker.rerank(state["question"], docs)
    filtered = [d for d in reranked if d.get("score", 0) > MIN_RELEVANCE]
    return {**state, "filtered_docs": filtered}


def should_retry(state: RAGState) -> str:
    """有证据就去生成，没有就重写查询（最多 2 次）"""
    if state.get("filtered_docs"):
        return "generate"
    if state.get("retry_count", 0) < 2:
        return "rewrite"
    return "generate"


def rewrite_query(state: RAGState) -> RAGState:
    """
    节点5：查询重写

    现有实现只是截取前半部分重试（弱）。教务场景更好的做法是补全同义表述
    （"挂科"→"不及格/补考"），但这需要词表，留待评估后再定。
    """
    retry = state.get("retry_count", 0) + 1
    question = state["question"]
    new_question = question[: max(1, len(question) // 2)] if len(question) > 10 else question
    return {**state, "retry_count": retry, "question": new_question}


async def generate_answer(state: RAGState) -> RAGState:
    """
    节点6：生成回答 + 引用校验（非流式路径）

    校验不通过时用 strict 模式重写一次；仍不通过则拒答，而不是把幻觉答案交给学生。
    """
    question = state["question"]
    docs = state.get("filtered_docs", [])
    history = state.get("chat_history", [])

    if not docs:
        return {
            **state,
            "generation": prompts.refusal_no_document(question),
            "citations": [],
            "verified": True,
            "refusal_reason": "no_document",
        }

    answer, citations = await generator.generate_with_citations(question, docs, history)

    result = verify_answer(answer, docs)
    if not result.ok:
        answer, citations = await generator.generate_with_citations(
            question, docs, history, strict=True
        )
        result = verify_answer(answer, docs)

    if not result.ok:
        reason = result.reason
        answer = (
            prompts.refusal_no_citation()
            if result.is_uncited
            else prompts.refusal_bad_citation()
        )
        return {
            **state,
            "generation": answer,
            "citations": [],
            "verified": True,
            "refusal_reason": reason,
        }

    return {
        **state,
        "generation": answer,
        "citations": build_citations(answer, docs),
        "verified": True,
        "refusal_reason": "",
    }


def verify_citations_node(state: RAGState) -> RAGState:
    """
    节点7：引用校验（图内兜底）

    闲聊分支无需引用；检索分支若生成结果里出现无效编号，直接降级为拒答。
    """
    if state.get("intent") == "chat":
        return {**state, "verified": True}

    docs = state.get("filtered_docs", [])
    generation = state.get("generation", "")
    result = verify_answer(generation, docs)

    if not result.ok:
        return {
            **state,
            "generation": prompts.refusal_bad_citation(),
            "citations": [],
            "verified": True,
            "refusal_reason": result.reason,
        }
    return {**state, "verified": True}


def format_output(state: RAGState) -> RAGState:
    return state


# ============================================================
# 图构建
# ============================================================

def build_evidence_graph():
    """只跑到「证据就绪」：给流式生成做前置，不含 LLM 生成节点"""
    graph = StateGraph(RAGState)
    graph.add_node("analyze", analyze_question)
    graph.add_node("route", route_question)
    graph.add_node("retrieve", retrieve_docs)
    graph.add_node("grade", grade_documents)
    graph.add_node("rewrite", rewrite_query)

    graph.set_entry_point("analyze")
    graph.add_edge("analyze", "route")
    graph.add_conditional_edges(
        "route",
        route_decision,
        {"direct_chat": END, "personal_data": END, "retrieve": "retrieve"},
    )
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges(
        "grade",
        should_retry,
        {"generate": END, "rewrite": "rewrite"},
    )
    graph.add_edge("rewrite", "retrieve")

    return graph.compile()


def build_rag_graph():
    """完整图：检索 + 生成 + 校验（批量评估、离线任务使用）"""
    graph = StateGraph(RAGState)
    graph.add_node("analyze", analyze_question)
    graph.add_node("route", route_question)
    graph.add_node("direct_chat", direct_chat)
    graph.add_node("retrieve", retrieve_docs)
    graph.add_node("grade", grade_documents)
    graph.add_node("rewrite", rewrite_query)
    graph.add_node("generate", generate_answer)
    graph.add_node("check", verify_citations_node)
    graph.add_node("format", format_output)

    graph.set_entry_point("analyze")
    graph.add_edge("analyze", "route")
    graph.add_conditional_edges(
        "route",
        route_decision,
        {"direct_chat": "direct_chat", "personal_data": END, "retrieve": "retrieve"},
    )
    graph.add_edge("direct_chat", "check")
    graph.add_edge("check", "format")
    graph.add_edge("format", END)

    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges(
        "grade",
        should_retry,
        {"generate": "generate", "rewrite": "rewrite"},
    )
    graph.add_edge("rewrite", "retrieve")
    graph.add_edge("generate", "check")

    return graph.compile()


_evidence_graph = None
_rag_graph = None


def get_evidence_graph():
    global _evidence_graph
    if _evidence_graph is None:
        _evidence_graph = build_evidence_graph()
    return _evidence_graph


def get_rag_graph():
    global _rag_graph
    if _rag_graph is None:
        _rag_graph = build_rag_graph()
    return _rag_graph


# ============================================================
# 流式执行
# ============================================================

def _initial_state(
    question: str,
    chat_history: list | None,
    filters: dict | None,
    user_id: str | None = None,
) -> RAGState:
    return {
        "question": question,
        "user_id": user_id or "",
        "chat_history": chat_history or [],
        "documents": [],
        "filtered_docs": [],
        "generation": "",
        "citations": [],
        "retry_count": 0,
        "analysis": "",
        "intent": "",
        "filters": filters or {},
        "verified": False,
        "refusal_reason": "",
    }


async def _stream_text(text: str) -> AsyncIterator[dict]:
    """把固定文案按 token 事件吐出，保持前端渲染路径统一"""
    for ch in text:
        yield {"type": "token", "content": ch}


async def _stream_personal_data(user_id: str, question: str) -> AsyncIterator[dict]:
    """个人数据分支：查库 → 模板化回答

    刻意不调 LLM：学分、绩点这类数字由数据库决定，模型只可能改写它。
    没有绑定学号时给明确的引导，而不是拿培养方案去凑一个"大概"的答案。
    """
    from app.core.database import async_session
    from app.services import student_service

    if not user_id:
        async for event in _stream_text(student_service.UNBOUND_HINT):
            yield event
        return

    try:
        async with async_session() as db:
            answer, bound = await student_service.answer_personal_question(
                db, user_id, question
            )
    except Exception as e:  # 数据库异常不应让整条 SSE 断掉
        logger.error(f"个人数据查询失败: {e}")
        async for event in _stream_text(prompts.notice_llm_error()):
            yield event
        return

    if not bound:
        yield {
            "type": "notice",
            "level": "info",
            "message": "尚未绑定学号，无法查询个人成绩与学分",
        }
    async for event in _stream_text(answer):
        yield event


async def run_rag(
    question: str,
    chat_history: list[dict] = None,
    filters: dict = None,
    user_id: str = None,
) -> AsyncIterator[dict]:
    """
    执行教务问答并流式返回

    事件类型：
    - token   ：正文增量
    - reset   ：丢弃已输出的正文（引用校验失败时使用），前端需清空当前气泡
    - citation：引用列表（仅包含答案真正引用过的来源）
    - notice  ：提示信息（未标注来源 / 生成失败等），不替换正文
    """
    state = await get_evidence_graph().ainvoke(
        _initial_state(question, chat_history, filters, user_id)
    )

    history = state.get("chat_history", [])

    # ---- 闲聊分支 ----
    if state.get("intent") == "chat":
        try:
            async for token in generator.stream_chat(question, history):
                yield {"type": "token", "content": token}
        except Exception:
            async for event in _stream_text(prompts.notice_llm_error()):
                yield event
        return

    # ---- 个人数据分支：查库 + 模板表达，不经 LLM ----
    if state.get("intent") == "query":
        async for event in _stream_personal_data(state.get("user_id", ""), question):
            yield event
        return

    docs = state.get("filtered_docs", [])

    # ---- 检索无结果：明确拒答，不编造 ----
    if not docs:
        yield {"type": "notice", "level": "info", "message": "知识库未命中相关条款"}
        async for event in _stream_text(prompts.refusal_no_document(question)):
            yield event
        return

    # ---- 检索有结果：真流式生成 + 增量引用校验 ----
    max_n = len(docs)
    buffer = ""
    scanned = 0

    try:
        async for token in generator.generate(question, docs, history):
            buffer += token

            # 只扫描新增片段（保留 4 字符重叠，避免 "[12" 被切断导致漏判）
            window = buffer[max(0, scanned - 4):]
            scanned = len(buffer)
            invalid = [n for n in extract_citation_indices(window) if n > max_n]

            if invalid:
                # 出现不存在的引用编号 → 立即中断，避免污染后续内容
                yield {"type": "reset"}
                yield {
                    "type": "notice",
                    "level": "warning",
                    "message": f"检测到无效引用编号 {invalid}，已中止并改为人工口径",
                }
                async for event in _stream_text(prompts.refusal_bad_citation()):
                    yield event
                return

            yield {"type": "token", "content": token}
    except Exception:
        yield {"type": "reset"}
        yield {"type": "notice", "level": "error", "message": "生成失败"}
        async for event in _stream_text(prompts.notice_llm_error()):
            yield event
        return

    # ---- 生成结束：整段复核 ----
    result = verify_answer(buffer, docs)

    if result.ok:
        citations = build_citations(buffer, docs)
        if citations:
            yield {"type": "citation", "data": citations}
    elif result.is_uncited:
        # 软提示：内容保留，但明确告诉学生"没有条款出处"
        yield {
            "type": "notice",
            "level": "info",
            "message": prompts.notice_uncited(),
        }
    else:
        yield {"type": "reset"}
        async for event in _stream_text(prompts.refusal_bad_citation()):
            yield event
