"""
问题路由器 — Agent 的"大脑"，判断用户意图

双层策略：
1. 规则引擎（快速、零成本）：匹配已知的闲聊/问候/功能询问模式
2. LLM 路由（精准、有成本）：对于规则无法判断的模糊问题，调用 LLM 分类

输出三种决策：
- "search"  → 进入 RAG 检索管线（查知识库）
- "query"   → 个人数据查询（成绩、学分、绩点），走数据库而不是知识库
- "chat"    → 进入直接聊天（不查知识库，自由对话）

为什么 query 要单独一类：
「我还差多少学分」和「毕业需要多少学分」看起来都含"学分"，但前者要查这个学生的成绩单，
后者要查培养方案。混在一起会出现「检索到培养方案，然后用它回答某个人的进度」这类错误——
数据类问题必须走结构化查询，且答案里的数字不能经过 LLM 复述。

为什么不用 LangChain Agent？
- 当前阶段只需要「意图分类」这一个 Agent 决策，不需要完整 Tool Calling 框架
- 规则引擎覆盖 90% 常见场景，零延迟零成本
- 状态图节点可独立替换，后续升级为完整 Agent 只改这一个节点
"""

import re
import logging
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class Intent(str, Enum):
    SEARCH = "search"   # 需要检索知识库
    QUERY = "query"     # 个人数据查询（成绩/学分/绩点）
    CHAT = "chat"       # 直接聊天，不需要检索


# ============================================================
# 规则引擎 — 匹配明确的闲聊/问候模式
# ============================================================

# 纯闲聊模式（不需要知识库的对话）
_CHAT_PATTERNS = [
    # 问候
    r'^(你好|您好|hi|hello|嗨|嗨喽|早上好|下午好|晚上好|good\s*morning|good\s*afternoon|good\s*evening)[\s!！。.,，]*$',
    r'^(在吗|在不在|有人在吗|有人吗)[\s?？!！。]*$',
    # 感谢
    r'^(谢谢|多谢|感谢|thanks|thank\s*you|3q|thx)[\s!！。.,，]*$',
    r'^(不客气|不用谢|没关系)[\s!！。]*$',
    # 告别
    r'^(再见|拜拜|bye|goodbye|回头见|下次见|88)[\s!！。]*$',
    # 自我介绍
    r'^(你是谁|你叫什么|你的名字|你是做什么的|你能做什么|你有什么功能|介绍.*自己)[\s?？!！。]*$',
    r'^(你是ai|你是人工智能|你是机器人|你是 chatbot)[\s?？!！。]*$',
    # 纯粹的情绪表达
    r'^[哈哈呵呵嘿嘿嘻嘻]{2,}[\s!！。]*$',
    r'^(不错|好的|ok|okay|嗯嗯|好的好的|明白了|知道了)[\s!！。]*$',
    # 无意义输入
    r'^(测试|test|test\s*test)[\s!！。]*$',
    r'^[.。!！?？\s]{1,10}$',  # 纯标点
    r'^[^\w\u4e00-\u9fff]+$',  # 纯符号/emoji（无字母数字与中文）
]

# 明确需要知识库的模式（教务场景强信号）
_SEARCH_SIGNALS = [
    # 学籍与培养方案
    r'(学分|绩点|GPA|均分|加权|平均分)',
    r'(培养方案|教学计划|课程设置|必修|选修|通识|公选|专业方向)',
    r'(重修|补考|缓考|免修|免听|清考|挂科|不及格|刷分)',
    r'(转专业|辅修|双学位|微专业|推免|保研|夏令营)',
    r'(毕业|学位|论文|答辩|实习|创新创业|第二课堂|素质拓展)',
    # 选课与考试
    r'(选课|退课|抢课|选课时间|教学日历|校历|考试安排|考场|监考)',
    r'(学籍|休学|复学|退学|转学|保留学籍|延长学制)',
    # 奖惩与资助
    r'(奖学金|助学金|助学贷款|勤工助学|处分|申诉|评优|评奖)',
    # 办事流程
    r'(怎么办理|如何申请|需要什么材料|办理流程|盖章|开证明|成绩单|在读证明)',
]

# 编译正则
_CHAT_REGEX = [re.compile(p, re.IGNORECASE) for p in _CHAT_PATTERNS]
_SEARCH_REGEX = [re.compile(p, re.IGNORECASE) for p in _SEARCH_SIGNALS]


# ============================================================
# 个人数据查询（data_query）— 三个条件同时成立才判定
# ============================================================

# 1. 指向本人
_QUERY_PERSONAL = re.compile(r'(我|本人|自己|咱)')
# 2. 问的是可结构化的数据字段
_QUERY_FIELD = re.compile(
    r'(学分|绩点|gpa|成绩|分数|多少分|挂了几|挂科|不及格|重修过|还差|修满|进度)',
    re.IGNORECASE,
)
# 3. 排除「怎么办/什么条件」这类要查规定的问法
_QUERY_PROCEDURE = re.compile(
    r'(怎么|如何|流程|条件|规定|政策|材料|申请|办理|要求是|需要什么|能不能|可不可以)'
)
# 隐含本人的省略问法：「还差多少学分」「绩点够 2.0 吗」
_QUERY_ELLIPSIS = re.compile(r'(还差|差多少|够不够|够\s*2\.0)')


def _looks_like_personal_data(question: str) -> bool:
    """判断是否在问「我的」成绩/学分/绩点

    注意顺序：先排除流程类问法，再判数据类。
    「我挂科了怎么办」含"挂科"但属于政策咨询，必须走检索。
    """
    if _QUERY_PROCEDURE.search(question):
        return False
    if not _QUERY_FIELD.search(question):
        return False
    return bool(_QUERY_PERSONAL.search(question) or _QUERY_ELLIPSIS.search(question))



def rule_based_route(question: str) -> Optional[Intent]:
    """
    基于规则的意图判断

    返回 None 表示规则无法判断，需要 LLM 介入
    """
    if not question or not question.strip():
        return Intent.CHAT

    question = question.strip()

    # 1. 先检查闲聊模式（高精度，低召回）
    for regex in _CHAT_REGEX:
        if regex.match(question):
            logger.debug(f"规则匹配 → 闲聊: {question[:50]}")
            return Intent.CHAT

    # 2. 个人数据查询（优先级高于检索：两类问题都含"学分/成绩"）
    if _looks_like_personal_data(question):
        logger.debug(f"规则匹配 → 个人数据: {question[:50]}")
        return Intent.QUERY

    # 3. 再检查知识库信号（搜索意图明确）
    for regex in _SEARCH_REGEX:
        if regex.search(question):
            logger.debug(f"规则匹配 → 检索: {question[:50]}")
            return Intent.SEARCH

    # 4. 极短且无实义的单字/双字 → 闲聊。稍长的让 LLM 判断
    if len(question) < 3:
        logger.debug(f"极短输入 → 闲聊: {question[:50]}")
        return Intent.CHAT

    # 5. 包含问号的问题大概率需要检索
    if '?' in question or '？' in question:
        if len(question) > 10:
            logger.debug(f"带问号长问题 → 检索: {question[:50]}")
            return Intent.SEARCH

    # 无法判断
    return None


# ============================================================
# LLM 路由 — 规则无法判断时调用
# ============================================================

_ROUTER_PROMPT = """你是一个问题分类器。判断学生的问题属于哪一类：

1. "query"  — 询问**本人**的成绩、学分、绩点等具体数据。
   例如：我还差多少学分、我绩点多少、我高数考了多少分、我挂了几门
2. "search" — 需要查询教务规定、流程、条件才能回答（不针对某个人的具体数据）。
   例如：选课时间、重修怎么报名、毕业需要多少学分、转专业条件、奖学金评定
3. "chat"   — 纯粹的闲聊社交，不需要任何资料就能回答。
   例如：问候、感谢、告别、问AI是谁、语气词

只回复一个词：query、search 或 chat。不要回复其他内容。

学生问题：{question}

分类："""


async def llm_based_route(question: str) -> Intent:
    """
    使用 LLM 判断问题意图（异步，适用于规则无法覆盖的模糊问题）

    用轻量 prompt + temperature=0 保证结果稳定
    """
    from app.rag.generator import AnswerGenerator, thinking_params
    from app.core.config import get_settings

    generator = AnswerGenerator()
    settings = get_settings()

    try:
        # 使用同一个 LLM 但走非流式、低 temperature 模式
        messages = [{"role": "user", "content": _ROUTER_PROMPT.format(question=question)}]

        client = generator.client
        response = await client.chat.completions.create(
            model=settings.llm_model,
            messages=messages,
            temperature=0.0,
            max_tokens=16,
            # 必须显式关闭思考：思考 token 会吃光 max_tokens，这里只会拿到空串
            extra_body=thinking_params(),
        )

        result = (response.choices[0].message.content or "").strip().lower()
        logger.debug(f"LLM 路由结果: {result} | 问题: {question[:80]}")

        if "query" in result:
            return Intent.QUERY
        elif "search" in result:
            return Intent.SEARCH
        elif "chat" in result:
            return Intent.CHAT
        else:
            # LLM 返回异常，默认走检索（安全策略）
            logger.warning(f"LLM 路由返回异常: {result}，默认检索")
            return Intent.SEARCH

    except Exception as e:
        logger.error(f"LLM 路由失败: {e}，默认检索")
        return Intent.SEARCH  # 失败时默认检索（宁可多查不少查）


# ============================================================
# 统一路由器
# ============================================================

class QuestionRouter:
    """
    问题路由器：规则优先，LLM 兜底

    使用方式：
        router = QuestionRouter()
        intent = await router.route("你好")
        # Intent.CHAT

        intent = await router.route("重修怎么报名")
        # Intent.SEARCH
    """

    def __init__(self, use_llm: bool = True):
        """
        Args:
            use_llm: 是否启用 LLM 路由兜底。测试环境可设为 False
        """
        self.use_llm = use_llm

    async def route(self, question: str) -> Intent:
        """
        判断问题意图

        流程：规则引擎 → (规则未命中 + LLM 模式) → LLM 判断 → 默认检索
        """
        # 第一层：规则引擎（零成本，覆盖 90%+ 场景）
        intent = rule_based_route(question)
        if intent is not None:
            return intent

        # 第二层：LLM 路由（处理模糊问题）
        if self.use_llm:
            try:
                return await llm_based_route(question)
            except Exception:
                pass

        # 最终兜底：默认检索
        logger.debug(f"路由兜底 → 默认检索: {question[:50]}")
        return Intent.SEARCH

    def route_sync(self, question: str) -> Intent:
        """
        同步路由（仅规则引擎，不使用 LLM）

        适用于不需要 LLM 的场景或测试环境
        """
        intent = rule_based_route(question)
        return intent if intent is not None else Intent.SEARCH
