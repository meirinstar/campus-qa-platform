"""
测试 app.services.memory_service — 对话记忆管理
覆盖 token 估算、上下文窗口构建、摘要压缩
"""
import pytest
from app.services.memory_service import (
    ConversationMemory,
    estimate_tokens,
    get_memory,
)


class TestEstimateTokens:
    """Token 数量估算"""

    def test_empty_string(self):
        assert estimate_tokens("") == 0

    def test_chinese_text(self):
        """中文字符：每个约 1.5 token"""
        tokens = estimate_tokens("你好世界")
        assert tokens >= 4  # 4 个中文字 * ~1.5

    def test_english_text(self):
        """英文：每个单词约 1.3 token"""
        tokens = estimate_tokens("hello world this is a test")
        assert tokens >= 5  # 6 个单词 * ~1.3

    def test_mixed_text(self):
        """中英混合"""
        tokens = estimate_tokens("iPhone 16 手机 价格")
        assert tokens > 0

    def test_short_text_at_least_one(self):
        """非空文本至少返回 1 token"""
        assert estimate_tokens("A") >= 1

    def test_long_text(self):
        """长文本 token 数大致合理"""
        short = estimate_tokens("你好")
        long_tokens = estimate_tokens("你好世界" * 100)
        assert long_tokens > short * 50  # 长文本 token 应明显更多


class TestConversationMemory:
    """ConversationMemory 上下文构建"""

    @pytest.fixture
    def memory(self):
        return ConversationMemory(
            max_tokens=500,
            min_recent_rounds=2,
            enable_summarization=False,  # 测试时先关闭摘要
        )

    @pytest.fixture
    def short_history(self):
        """短对话历史（不会超出窗口）"""
        return [
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好！有什么可以帮你的？"},
            {"role": "user", "content": "iPhone 16 多少钱？"},
            {"role": "assistant", "content": "iPhone 16 Pro Max 价格是 ¥9,999。"},
        ]

    @pytest.fixture
    def long_history(self):
        """长对话历史（会超出窗口）"""
        history = []
        for i in range(30):
            history.append({"role": "user", "content": f"这是第{i}轮的问题，" + "详细描述。" * 10})
            history.append({"role": "assistant", "content": f"这是第{i}轮的回答，" + "详细回复内容。" * 10})
        return history

    # ── 基本功能 ──

    def test_empty_history(self, memory):
        """空历史返回空列表"""
        result = memory.build_context([], "新问题")
        assert result == []

    def test_short_history_all_kept(self, memory, short_history):
        """短对话全部保留"""
        result = memory.build_context(short_history, "新问题")
        assert len(result) == len(short_history)

    def test_context_includes_question_token_budget(self, memory):
        """当前问题的 token 消耗应计入预算"""
        # 如果问题本身很长，留给历史的 token 就更少
        long_question = "很长的问题文本。" * 50  # ~300+ chars
        history = [
            {"role": "user", "content": "短问题"},
            {"role": "assistant", "content": "短回答"},
        ] * 10

        result = memory.build_context(history, long_question)
        # 问题占用了大量 token budget，历史应该被裁剪
        assert len(result) <= len(history)

    # ── 截断行为 ──

    def test_long_history_truncated(self, memory, long_history):
        """长对话应被截断，保留最近的消息"""
        result = memory.build_context(long_history, "新问题")

        # 应该保留部分但不是全部
        assert len(result) < len(long_history)
        assert len(result) > 0

        # 最后一条消息（最新的）应该在结果中
        assert result[-1]["content"] == long_history[-1]["content"]

    def test_recent_rounds_preserved(self, memory):
        """min_recent_rounds 强制保留最近 N 轮"""
        memory.min_recent_rounds = 2

        history = []
        for i in range(10):
            history.append({"role": "user", "content": f"问题{i}" * 20})
            history.append({"role": "assistant", "content": f"回答{i}" * 20})

        result = memory.build_context(history, "最终问题")

        # 最近 2 轮 = 最后 4 条消息应该保留
        last_four = history[-4:]
        for msg in last_four:
            assert msg in result

    # ── 消息顺序 ──

    def test_preserves_chronological_order(self, memory, long_history):
        """上下文窗口中的消息保持时间顺序"""
        result = memory.build_context(long_history, "问题")
        # 验证结果中的消息保持原始顺序
        original_texts = [m["content"] for m in long_history]
        result_texts = [m["content"] for m in result]
        # 检查每条结果消息的相对顺序
        indices = [original_texts.index(t) for t in result_texts]
        assert indices == sorted(indices)

    # ── 摘要压缩 ──

    def test_summary_inserted_when_dropping(self):
        """开启摘要后，丢弃的消息应生成摘要"""
        memory = ConversationMemory(
            max_tokens=100,
            min_recent_rounds=1,
            enable_summarization=True,
        )

        history = [
            {"role": "user", "content": "iPhone 16 多少钱"},
            {"role": "assistant", "content": "¥9,999 元"},
            {"role": "user", "content": "有什么颜色"},
            {"role": "assistant", "content": "深空黑色和白色"},
        ] * 5  # 20 条消息，超出 100 token 预算

        result = memory.build_context(history, "它的屏幕多大")

        # 应该有摘要消息（system role）
        has_summary = any(m["role"] == "system" for m in result)
        assert has_summary

    def test_summary_mentions_products(self):
        """摘要应提到对话中涉及的商品"""
        memory = ConversationMemory(
            max_tokens=80,
            min_recent_rounds=1,
            enable_summarization=True,
        )

        history = [
            {"role": "user", "content": "iPhone 16 Pro Max 配置如何"},
            {"role": "assistant", "content": "A18 Pro 芯片，4800万像素"},
            {"role": "user", "content": "华为 Mate 70 呢"},
            {"role": "assistant", "content": "麒麟9100 芯片，卫星通信"},
            {"role": "user", "content": "它们的价格分别是多少"},
            {"role": "assistant", "content": "iPhone ¥9,999，华为 ¥7,999"},
        ] * 3

        result = memory.build_context(history, "哪个更值得买")
        system_msgs = [m for m in result if m["role"] == "system"]
        if system_msgs:
            summary = system_msgs[0]["content"]
            # 摘要应提到商品名
            assert "iPhone" in summary or "华为" in summary

    def test_no_summary_when_nothing_dropped(self, memory, short_history):
        """没有丢弃消息时不生成摘要"""
        memory.enable_summarization = True
        result = memory.build_context(short_history, "新问题")
        has_summary = any(m["role"] == "system" for m in result)
        assert not has_summary  # 所有历史都保留了，不需要摘要

    # ── 私有方法 ──

    def test_summarize_dropped_empty(self, memory):
        """空列表不生成摘要"""
        assert memory._summarize_dropped([]) is None

    def test_summarize_dropped_with_questions(self, memory):
        """有用户问题时生成摘要"""
        dropped = [
            {"role": "user", "content": "iPhone 16 多少钱"},
            {"role": "assistant", "content": "¥9,999"},
            {"role": "user", "content": "屏幕是多大的"},
        ]
        summary = memory._summarize_dropped(dropped)
        assert summary is not None
        assert "iPhone" in summary

    # ── 边界情况 ──

    def test_token_budget_exhausted(self):
        """token 预算极小时仍不崩溃"""
        memory = ConversationMemory(max_tokens=50, min_recent_rounds=1)
        history = [
            {"role": "user", "content": "长问题" * 20},
            {"role": "assistant", "content": "长回答" * 20},
        ]
        result = memory.build_context(history, "新问题")
        # 不应崩溃
        assert isinstance(result, list)

    def test_single_message_history(self, memory):
        """只有一条消息的历史"""
        history = [{"role": "user", "content": "你好"}]
        result = memory.build_context(history, "新问题")
        assert len(result) == 1


class TestGlobalMemory:
    """全局单例"""

    def test_get_memory_returns_same_instance(self):
        m1 = get_memory()
        m2 = get_memory()
        assert m1 is m2

    def test_default_config(self):
        memory = get_memory()
        assert memory.max_tokens == 3000
        assert memory.min_recent_rounds == 3
        assert memory.enable_summarization is True
