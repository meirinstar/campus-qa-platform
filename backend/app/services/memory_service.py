"""
对话记忆管理服务 — Token 感知的上下文窗口 + 历史摘要压缩

解决的问题：
1. 简单按数量截断历史 → Token 感知截断（长回答和短回答占用不同）
2. 超长对话丢失早期上下文 → 自动摘要压缩，保留关键信息
3. 多轮指代消解 → 完整上下文让 LLM 理解"它""那个"等指代

使用场景：
- RAG 管线中为 generate_answer 提供裁剪后的上下文
- direct_chat 中为闲聊提供连贯的对话历史
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ============================================================
# Token 估算（无外部依赖）
# ============================================================

def estimate_tokens(text: str) -> int:
    """
    估算文本的 token 数量

    启发式规则（中文 + 英文混合）：
    - 中文字符：~1.5 token/字
    - 英文单词：~1.3 token/词
    - 数字/标点：~1 token

    精度足够用于上下文窗口管理，无需引入 tiktoken 依赖。
    """
    if not text:
        return 0

    import re

    # 中文字符计数
    chinese_chars = len(re.findall(r'[一-鿿㐀-䶿]', text))

    # 英文单词计数
    english_words = len(re.findall(r'[a-zA-Z]+', text))

    # 其余字符（数字、标点、空格等）
    remaining = len(text) - chinese_chars - sum(
        len(w) for w in re.findall(r'[a-zA-Z]+', text)
    )

    tokens = int(chinese_chars * 1.5 + english_words * 1.3 + remaining * 0.5)
    return max(tokens, 1)


# ============================================================
# 对话记忆管理器
# ============================================================

class ConversationMemory:
    """
    Token 感知的滑动窗口记忆

    策略：
    1. 从最新消息往前累加 token，直到接近上限
    2. 如果历史总 token 超限 + 开启了摘要 → 对早期消息做摘要压缩
    3. 始终保留最近 N 轮完整对话（保证指代消解）
    """

    def __init__(
        self,
        max_tokens: int = 3000,        # 上下文窗口上限
        min_recent_rounds: int = 3,    # 最少保留最近 N 轮完整对话
        enable_summarization: bool = True,  # 是否启用摘要压缩
    ):
        self.max_tokens = max_tokens
        self.min_recent_rounds = min_recent_rounds
        self.enable_summarization = enable_summarization

    def build_context(
        self,
        messages: list[dict],
        question: str,
    ) -> list[dict]:
        """
        从完整消息历史中构建上下文窗口

        Args:
            messages: 完整消息列表 [{"role": "user/assistant", "content": "..."}]
            question: 当前用户问题

        Returns:
            裁剪后的消息列表，保证 token 数在窗口内
        """
        if not messages:
            return []

        # 1. 从后往前选择消息，直到接近 token 上限
        selected = []
        current_tokens = estimate_tokens(question)

        # 先预留当前问题的 token
        reserved_for_answer = 1000  # 为 LLM 回答预留空间
        token_budget = self.max_tokens - reserved_for_answer - current_tokens

        # 从最新到最旧遍历
        reversed_msgs = list(reversed(messages))
        recent_count = 0  # 已选中的完整轮数
        selected_indices = []

        for i, msg in enumerate(reversed_msgs):
            msg_tokens = estimate_tokens(msg.get("content", ""))

            if current_tokens + msg_tokens <= token_budget:
                selected_indices.append(len(messages) - 1 - i)
                current_tokens += msg_tokens
                if msg.get("role") == "user":
                    recent_count += 1
            else:
                # 空间不够，如果是最近的 N 轮内则强制保留
                if recent_count < self.min_recent_rounds:
                    selected_indices.append(len(messages) - 1 - i)
                    current_tokens += msg_tokens
                    if msg.get("role") == "user":
                        recent_count += 1
                else:
                    break

        # 按原始顺序排列
        selected_indices.sort()
        selected = [messages[i] for i in selected_indices]

        # 2. 如果有被丢弃的早期消息，尝试摘要
        dropped_count = len(messages) - len(selected)
        if dropped_count > 0 and self.enable_summarization:
            early_summary = self._summarize_dropped(
                [messages[i] for i in range(len(messages)) if i not in set(selected_indices)]
            )
            if early_summary:
                # 摘要放在最前面
                selected.insert(0, {
                    "role": "system",
                    "content": f"[之前的对话摘要] {early_summary}",
                })

        logger.debug(
            f"Memory: {len(messages)} 条消息 → 选中 {len(selected)} 条"
            f" ({current_tokens} tokens, 丢弃 {dropped_count} 条)"
        )

        return selected

    def _summarize_dropped(self, dropped: list[dict]) -> Optional[str]:
        """
        对丢弃的早期消息生成简短摘要

        规则引擎版本（不需要 LLM 调用）：
        - 提取学生提出的问题作为摘要要点
        - 如果有课程名、专业、年级提及，保留为关键实体
        """
        if not dropped:
            return None

        import re

        user_questions = []
        mentioned_entities: set[str] = set()

        for msg in dropped:
            if msg.get("role") != "user":
                continue

            content = msg.get("content", "")

            # 提取用户问题（50 字以内作为摘要点）
            if len(content) <= 50:
                user_questions.append(content)
            else:
                user_questions.append(content[:50] + "...")

            # 提取教务关键实体：课程（书名号）、专业、年级
            entity_patterns = [
                r'《([^》]{2,30})》',
                r'(高等数学|线性代数|概率论与数理统计|大学英语|大学物理|数据结构|'
                r'计算机组成原理|操作系统|计算机网络|数据库原理|编译原理)',
                r'(计算机科学与技术|软件工程|人工智能|数据科学与大数据技术|'
                r'电子信息工程|通信工程|自动化|机械设计制造及其自动化)',
                r'(20\d{2}\s*级)',
            ]
            for pattern in entity_patterns:
                mentioned_entities.update(re.findall(pattern, content))

        parts = []
        if mentioned_entities:
            entities = [e for e in mentioned_entities if e][:5]
            if entities:
                parts.append(f"学生曾咨询: {', '.join(entities)}。")

        if user_questions:
            # 只保留最近 5 条问题摘要
            recent_questions = user_questions[-5:]
            if len(recent_questions) >= 2:
                parts.append(f"历史问题包括: {'; '.join(recent_questions)}。")

        return ' '.join(parts) if parts else None

    async def summarize_with_llm(
        self,
        messages: list[dict],
        generator=None,
    ) -> Optional[str]:
        """
        使用 LLM 生成对话摘要（异步，精度更高）

        Args:
            messages: 需要摘要的消息
            generator: AnswerGenerator 实例

        Returns:
            摘要文本，或 None（LLM 调用失败时）
        """
        if not messages or not generator:
            return None

        conversation_text = '\n'.join(
            f"{'用户' if m['role'] == 'user' else '助手'}: {m.get('content', '')[:200]}"
            for m in messages[-20:]
        )

        summary_prompt = (
            "请用一句话总结以下对话中学生关注的核心问题，保留课程名、专业、年级等关键实体：\n\n"
            f"{conversation_text}\n\n"
            "摘要："
        )

        try:
            client = generator.client
            from app.core.config import get_settings
            from app.rag.generator import thinking_params
            response = await client.chat.completions.create(
                model=get_settings().llm_model,
                messages=[{"role": "user", "content": summary_prompt}],
                temperature=0.0,
                max_tokens=200,
                # 摘要只要一句话，审计/思考 token 会把 200 的预算吃光
                extra_body=thinking_params(),
            )
            summary = response.choices[0].message.content
            return summary.strip() if summary else None
        except Exception as e:
            logger.warning(f"LLM 摘要生成失败: {e}")
            return None


# ============================================================
# 全局单例
# ============================================================

# 默认配置：3000 token 上下文窗口（约 5 轮带资料的长问答，超出后摘要压缩）
# 注意：这里限制的是喂给模型的历史长度，与模型自身的 1M 上下文无关，
# 压小是为了控制成本与延迟，不是模型装不下。
_default_memory = ConversationMemory(
    max_tokens=3000,
    min_recent_rounds=3,
    enable_summarization=True,
)


def get_memory() -> ConversationMemory:
    """获取默认的记忆管理器实例"""
    return _default_memory
