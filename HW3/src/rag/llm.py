"""Ollama LLM 建構介面（B1，規格 3.1）。

- 依 config `[llm]` 建立 `ChatOllama`，透過 `reasoning=not disable_thinking` 關閉 Qwen3 思考模式。
- 預設 (`cfg=None, use_cache=True`) 在同一個 process 內重用實例；傳入 `cfg` 或 `use_cache=False` 時新建。
- `validate_model_on_init=True` 會在連不到 Ollama 或模型未 pull 時拋出 `ValueError`。
"""
from __future__ import annotations

from functools import cache

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_ollama import ChatOllama

from rag.config import get_config


def _build_chat_ollama(cfg: dict) -> BaseChatModel:
    llm_cfg = cfg["llm"]
    return ChatOllama(
        model=str(llm_cfg["model"]),
        temperature=float(llm_cfg["temperature"]),
        num_ctx=int(llm_cfg["num_ctx"]),
        reasoning=not bool(llm_cfg["disable_thinking"]),
        validate_model_on_init=True,
    )


@cache
def _cached_llm() -> BaseChatModel:
    return _build_chat_ollama(get_config())


def get_llm(cfg: dict | None = None, *, use_cache: bool = True) -> BaseChatModel:
    """回傳設定好的 `ChatOllama` 實例。"""
    if cfg is None and use_cache:
        return _cached_llm()
    return _build_chat_ollama(get_config() if cfg is None else cfg)
