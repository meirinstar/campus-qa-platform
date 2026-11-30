"""
LLM 答案生成器（流式 + 非流式）

教务场景改造点：
1. 参考资料按「《文档》条款（页码）」打标签，模型可直接复用为引用编号
2. 强制要求每个结论带 [n] 引用，并提供 strict 模式用于"校验失败后重写"
3. 闲聊走独立的 system prompt，不再复用问答提示词
"""
from typing import AsyncIterator
from openai import AsyncOpenAI
from app.core.config import get_settings
from app.rag import prompts
from app.rag.citation import build_citations, doc_label

settings = get_settings()


class AnswerGenerator:
    """基于 OpenAI 兼容 API 的答案生成器"""

    def __init__(self):
        self._client = None

    @property
    def client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=settings.llm_api_key,
                base_url=settings.llm_base_url,
            )
        return self._client

    def _system_prompt(self) -> str:
        s = get_settings()
        return prompts.SYSTEM_PROMPT.format(
            campus=s.campus_name,
            contact=f"{s.contact_dept}（电话：{s.contact_phone}）",
        )

    async def generate(
        self,
        question: str,
        context_docs: list[dict],
        chat_history: list[dict],
        strict: bool = False,
    ) -> AsyncIterator[str]:
        """
        流式生成答案

        Args:
            strict: 引用校验失败后的重写模式 —— temperature 归零 + 追加强约束，
                    避免模型再次"忘记"标注来源
        """
        context_parts = [
            f"{doc_label(doc, i + 1)}\n{doc.get('content', '')}"
            for i, doc in enumerate(context_docs)
        ]
        context_text = "\n\n".join(context_parts) if context_parts else "（本次没有检索到相关资料）"

        system = self._system_prompt()
        if strict:
            system += prompts.STRICT_SUFFIX.format(max_n=max(1, len(context_docs)))

        messages = [{"role": "system", "content": system}]

        for msg in chat_history[-10:]:  # 最近 5 轮
            messages.append({"role": msg["role"], "content": msg["content"]})

        messages.append(
            {
                "role": "user",
                "content": (
                    f"【参考资料】\n{context_text}\n\n"
                    f"【学生问题】{question}\n\n"
                    "请依据上述资料回答，并在每个结论后标注引用编号。"
                ),
            }
        )

        stream = await self.client.chat.completions.create(
            model=get_settings().llm_model,
            messages=messages,
            stream=True,
            temperature=0.0 if strict else 0.3,
            max_tokens=2000,
        )

        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def generate_with_citations(
        self,
        question: str,
        context_docs: list[dict],
        chat_history: list[dict] = None,
        strict: bool = False,
    ) -> tuple[str, list]:
        """
        非流式生成（返回答案文本 + 仅被实际引用的来源）

        注意：citations 不再等于 context_docs，而是从答案中解析出的真实引用，
        这样"来源"才能和正文对得上。
        """
        full_answer = ""
        async for token in self.generate(
            question, context_docs, chat_history or [], strict=strict
        ):
            full_answer += token

        return full_answer, build_citations(full_answer, context_docs)

    async def stream_chat(
        self,
        question: str,
        chat_history: list[dict] = None,
    ) -> AsyncIterator[str]:
        """闲聊流式生成（不检索、不要求引用）"""
        s = get_settings()
        messages = [
            {"role": "system", "content": prompts.CHAT_PROMPT.format(campus=s.campus_name)}
        ]

        for msg in (chat_history or [])[-10:]:
            messages.append({"role": msg["role"], "content": msg["content"]})

        messages.append({"role": "user", "content": question})

        stream = await self.client.chat.completions.create(
            model=s.llm_model,
            messages=messages,
            stream=True,
            temperature=0.7,
            max_tokens=500,
        )

        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


_generator = None


def get_generator() -> AnswerGenerator:
    global _generator
    if _generator is None:
        _generator = AnswerGenerator()
    return _generator
