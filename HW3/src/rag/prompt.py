"""Prompt 模板與 RAG / Plain LCEL chain（B1，規格 3.2）。"""
from __future__ import annotations

import re

from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnableBranch, RunnableLambda, RunnablePassthrough

from rag.config import get_config
from rag.llm import get_llm

NO_ANSWER_TEXT = "I don't know based on the given documents."
DEFAULT_MAX_PASSAGE_CHARS = 3000

RAG_SYSTEM_PROMPT = (
    "You are a question-answering assistant. Answer ONLY using the documents provided.\n"
    f'If the documents do not contain the answer, reply "{NO_ANSWER_TEXT}"\n'
    "Cite the supporting documents using their bracketed IDs, e.g. [clueweb09-en0000-04-00001].\n"
    "Keep the answer concise."
)

PLAIN_SYSTEM_PROMPT = (
    "You are a question-answering assistant.\n"
    "Keep the answer concise."
)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_thinking(text: str) -> str:
    """剝除輸出中殘留的 `<think>...</think>` 區塊並清理前後空白。"""
    return _THINK_RE.sub("", text).strip()


def _truncate_passage(text: str, max_words: int, max_chars: int) -> str:
    words = text.split()
    truncated = len(words) > max_words
    out = " ".join(words[:max_words])
    if len(out) > max_chars:
        out = out[:max_chars].rstrip()
        truncated = True
    return f"{out}..." if truncated else out


def format_docs(
    docs: list[Document],
    max_words: int | None = None,
    max_chars: int = DEFAULT_MAX_PASSAGE_CHARS,
) -> str:
    """將檢索結果格式化為 prompt 的 `Documents` 區塊。"""
    if max_words is None:
        max_words = int(get_config()["retrieval"]["prompt_passage_max_words"])
    blocks: list[str] = []
    for doc in docs:
        trec_id = doc.metadata.get("trec_id") or ""
        url = doc.metadata.get("url") or ""
        body = _truncate_passage(doc.page_content, max_words, max_chars)
        blocks.append(f"[{trec_id}] ({url})\n{body}")
    return "\n\n".join(blocks)


def build_rag_chain(
    llm: BaseChatModel | None = None,
    *,
    use_cache: bool = True,
) -> Runnable:
    """建立有 RAG 的 LCEL chain；輸入 `{"question": str, "docs": list[Document]}`。"""
    target_llm = llm if llm is not None else get_llm(use_cache=use_cache)
    prompt = ChatPromptTemplate.from_messages([
        ("system", RAG_SYSTEM_PROMPT),
        ("human", "Documents:\n{context}\n\nQuestion: {question}"),
    ])
    llm_chain = (
        RunnablePassthrough.assign(context=lambda x: format_docs(x["docs"]))
        | prompt
        | target_llm
        | StrOutputParser()
        | RunnableLambda(strip_thinking)
    )
    return RunnableBranch(
        (lambda x: not x.get("docs"), RunnableLambda(lambda _: NO_ANSWER_TEXT)),
        llm_chain,
    )


def build_plain_chain(
    llm: BaseChatModel | None = None,
    *,
    use_cache: bool = True,
) -> Runnable:
    """建立無 RAG baseline 的 LCEL chain；輸入 `{"question": str}`。"""
    target_llm = llm if llm is not None else get_llm(use_cache=use_cache)
    prompt = ChatPromptTemplate.from_messages([
        ("system", PLAIN_SYSTEM_PROMPT),
        ("human", "{question}"),
    ])
    return prompt | target_llm | StrOutputParser() | RunnableLambda(strip_thinking)
