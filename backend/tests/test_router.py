"""
测试 app.rag.router — Agent 问题路由器
覆盖规则引擎 + LLM 路由 + 统一接口 + 边界情况
"""
import pytest
from app.rag.router import (
    QuestionRouter,
    Intent,
    rule_based_route,
)


class TestRuleBasedRoute:
    """规则引擎 — 明确的闲聊/检索场景，不需要 LLM"""

    # ── 闲聊场景 ──

    @pytest.mark.parametrize("question", [
        "你好",
        "您好",
        "hi",
        "hello",
        "嗨",
        "早上好",
        "下午好",
        "晚上好",
        "在吗",
        "在不在",
        "有人在吗",
    ])
    def test_greetings_are_chat(self, question):
        """问候语 → 闲聊"""
        assert rule_based_route(question) == Intent.CHAT

    @pytest.mark.parametrize("question", [
        "谢谢",
        "多谢",
        "感谢",
        "thanks",
        "thank you",
    ])
    def test_thanks_are_chat(self, question):
        """感谢 → 闲聊"""
        assert rule_based_route(question) == Intent.CHAT

    @pytest.mark.parametrize("question", [
        "再见",
        "拜拜",
        "bye",
        "回头见",
        "88",
    ])
    def test_goodbye_are_chat(self, question):
        """告别 → 闲聊"""
        assert rule_based_route(question) == Intent.CHAT

    @pytest.mark.parametrize("question", [
        "你是谁",
        "你叫什么",
        "你能做什么",
        "你有什么功能",
        "介绍一下你自己",
    ])
    def test_self_intro_are_chat(self, question):
        """自我介绍问题 → 闲聊"""
        assert rule_based_route(question) == Intent.CHAT

    def test_laughter_is_chat(self):
        """纯表情/语气 → 闲聊"""
        assert rule_based_route("哈哈哈哈") == Intent.CHAT
        assert rule_based_route("呵呵") == Intent.CHAT

    def test_acknowledgment_is_chat(self):
        """确认/认同 → 闲聊"""
        assert rule_based_route("好的") == Intent.CHAT
        assert rule_based_route("明白了") == Intent.CHAT
        assert rule_based_route("ok") == Intent.CHAT

    def test_very_short_input_is_chat(self):
        """极短输入 → 闲聊"""
        assert rule_based_route("嗯") == Intent.CHAT
        assert rule_based_route("哦") == Intent.CHAT
        assert rule_based_route("好") == Intent.CHAT

    def test_punctuation_only_is_chat(self):
        """纯标点 → 闲聊"""
        assert rule_based_route("...") == Intent.CHAT
        assert rule_based_route("？？") == Intent.CHAT

    # ── 检索场景 ──

    @pytest.mark.parametrize("question", [
        "一学期最多能选多少学分",
        "毕业要修满多少学分",
        "绩点怎么算",
        "平均学分绩点怎么提高",
        "选修课学分不够怎么办",
    ])
    def test_credit_questions_are_search(self, question):
        """学分/绩点类问题 → 检索"""
        assert rule_based_route(question) == Intent.SEARCH

    @pytest.mark.parametrize("question", [
        "重修怎么报名",
        "缓考需要什么条件",
        "补考什么时候考",
        "挂科了还能保研吗",
        "免修怎么申请",
    ])
    def test_exam_questions_are_search(self, question):
        """考试/重修/缓考 → 检索"""
        assert rule_based_route(question) == Intent.SEARCH

    @pytest.mark.parametrize("question", [
        "什么时候开始选课",
        "选课结束后还能退课吗",
        "转专业需要什么条件",
        "辅修有什么要求",
        "休学最多能休多久",
    ])
    def test_academic_affairs_are_search(self, question):
        """学籍与选课事务 → 检索"""
        assert rule_based_route(question) == Intent.SEARCH

    @pytest.mark.parametrize("question", [
        "奖学金怎么申请",
        "助学金需要什么材料",
        "受到处分可以申诉吗",
        "勤工助学岗位在哪报名",
    ])
    def test_award_and_discipline_are_search(self, question):
        """奖惩与资助 → 检索"""
        assert rule_based_route(question) == Intent.SEARCH

    @pytest.mark.parametrize("question", [
        "成绩单怎么开",
        "在读证明去哪里盖章",
        "学籍异动怎么办理",
        "毕业审核流程是什么",
    ])
    def test_procedure_questions_are_search(self, question):
        """办事流程 → 检索"""
        assert rule_based_route(question) == Intent.SEARCH

    def test_long_question_with_question_mark_is_search(self):
        """长问题+问号 → 检索"""
        assert rule_based_route("请问大二下学期想申请转专业需要准备哪些材料？") == Intent.SEARCH

    # ── 边界：规则无法判断 → 返回 None ──

    def test_ambiguous_short_returns_none(self):
        """模糊短问题 → 规则无法判断"""
        # "怎么样" 太短，不触发任何规则，但可能超 5 字符
        # 实际上 "怎么样" = 3 chars, < 5, 会走短输入 → CHAT
        # 需要找一个真正无法判断的
        result = rule_based_route("今天天气真好")
        # 长度 > 5，无教务信号，无闲聊模式，无问号 → None
        assert result is None

    def test_empty_string_is_chat(self):
        assert rule_based_route("") == Intent.CHAT

    def test_whitespace_only_is_chat(self):
        assert rule_based_route("   ") == Intent.CHAT


class TestIntentEnum:
    """Intent 枚举值"""

    def test_search_value(self):
        assert Intent.SEARCH.value == "search"

    def test_chat_value(self):
        assert Intent.CHAT.value == "chat"


class TestQuestionRouterSync:
    """QuestionRouter 同步路由（仅规则）"""

    @pytest.fixture
    def router(self):
        return QuestionRouter(use_llm=False)

    def test_chat_intent(self, router):
        intent = router.route_sync("你好")
        assert intent == Intent.CHAT

    def test_search_intent(self, router):
        intent = router.route_sync("重修怎么报名")
        assert intent == Intent.SEARCH

    def test_ambiguous_defaults_to_search(self, router):
        """模糊问题默认走检索（安全策略）"""
        intent = router.route_sync("今天星期几")
        assert intent == Intent.SEARCH


class TestQuestionRouterAsync:
    """QuestionRouter 异步路由（规则 + LLM 兜底）"""

    @pytest.fixture
    def router(self):
        return QuestionRouter(use_llm=True)

    @pytest.mark.asyncio
    async def test_chat_greeting(self, router):
        """问候应被规则引擎直接捕获（不调 LLM）"""
        intent = await router.route("你好")
        assert intent == Intent.CHAT

    @pytest.mark.asyncio
    async def test_search_policy(self, router):
        """教务政策问题应被规则引擎直接捕获"""
        intent = await router.route("重修怎么报名")
        assert intent == Intent.SEARCH

    @pytest.mark.asyncio
    async def test_ambiguous_with_llm(self, router):
        """
        模糊问题应走 LLM 路由

        注意：此测试需要 LLM API Key 配置。
        如果 API Key 未配置，LLM 路由会失败并 fallback 到 SEARCH。
        """
        intent = await router.route("今天天气真好适合逛街")
        # 无论 LLM 返回什么，不应崩溃
        assert intent in (Intent.CHAT, Intent.SEARCH)


class TestRouterEdgeCases:
    """极端情况"""

    @pytest.fixture
    def router(self):
        return QuestionRouter(use_llm=False)

    def test_very_long_question(self, router):
        """超长问题不应出错"""
        long_q = "请问" + "学分绩点和选课规则" * 100 + "的具体要求"
        intent = router.route_sync(long_q)
        assert intent == Intent.SEARCH  # 不含"我"，是政策咨询

    def test_very_long_personal_question(self, router):
        """超长的个人数据问题仍应识别为 query，而不是被长度带偏"""
        long_q = "我想知道" + "我的学分绩点" * 50 + "还差多少"
        assert router.route_sync(long_q) == Intent.QUERY

    def test_special_characters(self, router):
        """特殊字符问题"""
        intent = router.route_sync("@#$%^&*()")
        assert intent == Intent.CHAT  # 无意义输入 → 闲聊

    def test_mixed_english_chinese(self, router):
        """中英混合"""
        assert router.route_sync("GPA 和学分怎么换算") == Intent.SEARCH

    def test_negative_query(self, router):
        """否定式问题"""
        assert router.route_sync("是不是不能申请缓考") == Intent.SEARCH

    def test_router_defaults_to_search_on_unknown(self, router):
        """路由兜底策略：无法判断 → SEARCH（宁可多查）"""
        # 关闭 LLM 的 router，模糊问题应该 fallback 到 SEARCH
        assert router.route_sync("一些无关的话题") == Intent.SEARCH
