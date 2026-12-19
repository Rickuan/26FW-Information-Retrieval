"""LLM client abstraction, retry/rate-limit wrapper, and disk cache (T05-01).

All LLM calls go through a provider-agnostic `LLMClient` protocol so switching
between Google AI Studio (OpenAI-compatible endpoint), Groq, OpenRouter, or
`MockLLMClient` only changes config. Cache files never store API keys.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence

from qe_ir.config import Config

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_API_KEY_ENV = "LLM_API_KEY"
DEMO_CACHE_MARKER = "llm_demo"


@dataclass(frozen=True)
class LLMResponse:
    """Unified response returned by any `LLMClient` implementation."""

    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


class LLMClient(Protocol):
    """Provider-agnostic LLM client interface."""

    def generate(
        self,
        model: str,
        prompt: str,
        params: Mapping[str, Any] | None = None,
    ) -> LLMResponse: ...


def cache_key(
    model: str,
    prompt: str,
    params: Mapping[str, Any] | None = None,
) -> str:
    """Compute deterministic sha256 cache key from `(model, prompt, params)`."""
    payload = {
        "model": model,
        "params": dict(params or {}),
        "prompt": prompt,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def ensure_not_demo_cache(cache_dir: Path | str) -> Path:
    """Guardrail: forbid evaluation/formal paths from reading or writing `llm_demo`."""
    path = Path(cache_dir)
    if DEMO_CACHE_MARKER in path.parts:
        raise ValueError(f"Formal/eval cache must not point to demo cache dir: {path}")
    return path


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_api_key(
    cfg: Config,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Resolve API key from env (`[llm].api_key_env`) first, then `[llm].api_key`."""
    env = os.environ if environ is None else environ
    env_name = cfg.get("llm", "api_key_env", DEFAULT_API_KEY_ENV)
    if isinstance(env_name, str) and env_name:
        val = env.get(env_name, "").strip()
        if val:
            return val
    fallback = cfg.get("llm", "api_key", "")
    if isinstance(fallback, str) and fallback.strip():
        return fallback.strip()
    raise RuntimeError(
        f"Missing LLM API key: set env var {env_name!r} or [llm].api_key in config.local.toml"
    )


class DiskCache:
    """JSON disk cache keyed by `cache_key(model, prompt, params)`."""

    def __init__(self, cache_dir: Path | str, *, allow_demo: bool = False) -> None:
        path = Path(cache_dir)
        self.cache_dir = path if allow_demo else ensure_not_demo_cache(path)

    def path_for(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def exists(self, key: str) -> bool:
        return self.path_for(key).is_file()

    def get(self, key: str) -> LLMResponse | None:
        p = self.path_for(key)
        if not p.is_file():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        usage = data.get("usage", {})
        return LLMResponse(
            text=data["text"],
            model=data["model"],
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            total_tokens=int(usage.get("total_tokens", 0)),
            cost_usd=float(data.get("cost_usd", 0.0)),
            metadata=dict(data.get("metadata", {})),
        )

    def put(
        self,
        key: str,
        model: str,
        prompt: str,
        params: Mapping[str, Any] | None,
        response: LLMResponse,
    ) -> Path:
        """Persist response without ever storing API keys."""
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "key": key,
            "model": model,
            "prompt": prompt,
            "params": dict(params or {}),
            "text": response.text,
            "usage": {
                "prompt_tokens": response.prompt_tokens,
                "completion_tokens": response.completion_tokens,
                "total_tokens": response.total_tokens,
            },
            "cost_usd": response.cost_usd,
            "metadata": dict(response.metadata),
            "ts": _utc_now_iso(),
        }
        p = self.path_for(key)
        p.write_text(
            json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        return p


class MockLLMClient:
    """Deterministic mock LLM client for tests and offline dry runs."""

    def __init__(
        self,
        responses: Mapping[str, str] | None = None,
        *,
        failures: Mapping[str, list[Exception]] | None = None,
        default_response: str = "",
        prompt_tokens: int = 10,
        completion_tokens: int = 10,
    ) -> None:
        self.responses = dict(responses or {})
        self.failures = {k: list(v) for k, v in (failures or {}).items()}
        self.default_response = default_response
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    @classmethod
    def from_fixture(cls, path: Path | str, **kwargs: Any) -> MockLLMClient:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data.get("responses", {}), **kwargs)

    def _lookup(self, prompt: str) -> str:
        if prompt in self.responses:
            return self.responses[prompt]
        for key, text in self.responses.items():
            if key in prompt:
                return text
        return self.default_response

    def generate(
        self,
        model: str,
        prompt: str,
        params: Mapping[str, Any] | None = None,
    ) -> LLMResponse:
        params_dict = dict(params or {})
        self.calls.append((model, prompt, params_dict))
        for key, exc_list in self.failures.items():
            if (key == prompt or key in prompt) and exc_list:
                raise exc_list.pop(0)
        text = self._lookup(prompt)
        return LLMResponse(
            text=text,
            model=model,
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            total_tokens=self.prompt_tokens + self.completion_tokens,
            cost_usd=0.0,
            metadata={"provider": "mock"},
        )


class OpenAICompatClient:
    """OpenAI-compatible HTTP/SDK client (e.g. Google AI Studio, Groq, OpenRouter)."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = 60.0,
    ) -> None:
        self._base_url = base_url
        self._timeout = timeout
        self._api_key = api_key
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            from openai import OpenAI  # lazy import: keep core/CI independent

            self._client = OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
            )
        return self._client

    def generate(
        self,
        model: str,
        prompt: str,
        params: Mapping[str, Any] | None = None,
    ) -> LLMResponse:
        if not model:
            raise ValueError("LLM model id is empty; set [llm].model in config.toml")
        client = self._get_client()
        kwargs: dict[str, Any] = dict(params or {})
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            **kwargs,
        )
        content = resp.choices[0].message.content or ""
        usage = getattr(resp, "usage", None)
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        t_tok = int(getattr(usage, "total_tokens", p_tok + c_tok) or (p_tok + c_tok))
        return LLMResponse(
            text=content,
            model=model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=t_tok,
            cost_usd=0.0,
            metadata={"provider": "openai-compat", "base_url": self._base_url},
        )


class CachedLLMClient:
    """Wraps an `LLMClient` with disk cache, RPM rate limiting, and retry backoff."""

    def __init__(
        self,
        client: LLMClient,
        cache: DiskCache,
        *,
        max_retries: int = 3,
        rate_limit_rpm: float = 0.0,
        backoff_base: float = 1.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.cache = cache
        self.max_retries = max(0, int(max_retries))
        self.rate_limit_rpm = float(rate_limit_rpm)
        self.backoff_base = float(backoff_base)
        self._sleep = sleep_fn
        self._clock = clock_fn
        self._last_call_ts: float | None = None

    def _wait_rate_limit(self) -> None:
        if self.rate_limit_rpm <= 0:
            return
        min_interval = 60.0 / self.rate_limit_rpm
        now = self._clock()
        if self._last_call_ts is not None:
            wait = min_interval - (now - self._last_call_ts)
            if wait > 0:
                self._sleep(wait)
        self._last_call_ts = self._clock()

    def generate(
        self,
        model: str,
        prompt: str,
        params: Mapping[str, Any] | None = None,
        *,
        use_cache: bool = True,
        write_cache: bool = True,
    ) -> tuple[LLMResponse, bool]:
        """Return `(response, cache_hit)`."""
        key = cache_key(model, prompt, params)
        if use_cache:
            cached = self.cache.get(key)
            if cached is not None:
                return cached, True

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._wait_rate_limit()
            try:
                resp = self.client.generate(model, prompt, params)
                if write_cache:
                    self.cache.put(key, model, prompt, params, resp)
                return resp, False
            except Exception as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    break
                delay = self.backoff_base * (2**attempt)
                if delay > 0:
                    self._sleep(delay)
        assert last_exc is not None
        raise last_exc


# ---------- Prompt v1 loading & resumable batch generation (T05-02) ----------

_PROMPT_VER_RE = re.compile(r"^#\s*prompt_ver:\s*(\S+)\s*$", re.MULTILINE)


def load_prompt_template(path: Path | str) -> str:
    """Read prompt template text from disk."""
    return Path(path).read_text(encoding="utf-8")


def extract_prompt_ver(template: str, fallback: str = "v1") -> str:
    """Extract `# prompt_ver: <ver>` header marker from a prompt template."""
    match = _PROMPT_VER_RE.search(template)
    return match.group(1) if match else fallback


def render_prompt(template: str, query: str) -> str:
    """Strip leading comment header lines and substitute `{query}`."""
    body_lines = [line for line in template.splitlines() if not line.startswith("#")]
    body = "\n".join(body_lines).strip()
    return body.replace("{query}", query)


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token) for dry-run budgeting."""
    return max(1, (len(text) + 3) // 4)


@dataclass
class BatchResult:
    """Summary of a resumable batch LLM generation run."""

    total: int
    cache_hits: int
    pending: int
    generated: int
    estimated_tokens: int
    estimated_cost_usd: float
    actual_cost_usd: float
    stopped_for_budget: bool
    failures: list[dict[str, str]] = field(default_factory=list)


def generate_batch(
    queries: Sequence[Mapping[str, str]],
    client: CachedLLMClient,
    *,
    model: str,
    prompt_template: str,
    params: Mapping[str, Any] | None = None,
    dry_run: bool = False,
    max_budget_usd: float = 0.0,
    est_cost_per_1k_tokens: float = 0.0,
    est_completion_tokens: int = 120,
    failure_log_path: Path | str | None = None,
) -> BatchResult:
    """Generate LLM responses for a batch of queries with resume and budget guard.

    Each item in `queries` must contain `"qid"` and `"query"`. Already-cached
    entries are skipped automatically (resume). If `max_budget_usd` is exceeded
    by estimated or cumulative cost, execution halts immediately.
    """
    params_dict = dict(params or {})
    total = len(queries)
    cache_hits = 0
    to_call: list[tuple[str, str, str, int]] = []

    for row in queries:
        qid = str(row["qid"])
        query = str(row["query"])
        prompt = render_prompt(prompt_template, query)
        key = cache_key(model, prompt, params_dict)
        if client.cache.exists(key):
            cache_hits += 1
        else:
            est_tok = estimate_tokens(prompt) + est_completion_tokens
            to_call.append((qid, query, prompt, est_tok))

    est_tokens = sum(item[3] for item in to_call)
    est_cost = (est_tokens / 1000.0) * est_cost_per_1k_tokens
    pending = len(to_call)

    if dry_run:
        return BatchResult(
            total=total,
            cache_hits=cache_hits,
            pending=pending,
            generated=0,
            estimated_tokens=est_tokens,
            estimated_cost_usd=est_cost,
            actual_cost_usd=0.0,
            stopped_for_budget=False,
        )

    if est_cost > max_budget_usd + 1e-12:
        return BatchResult(
            total=total,
            cache_hits=cache_hits,
            pending=pending,
            generated=0,
            estimated_tokens=est_tokens,
            estimated_cost_usd=est_cost,
            actual_cost_usd=0.0,
            stopped_for_budget=True,
        )

    generated = 0
    actual_cost = 0.0
    stopped = False
    failures: list[dict[str, str]] = []

    for qid, query, prompt, _ in to_call:
        if actual_cost > max_budget_usd + 1e-12:
            stopped = True
            break
        try:
            resp, _ = client.generate(model, prompt, params_dict)
            actual_cost += resp.cost_usd
            generated += 1
            if actual_cost > max_budget_usd + 1e-12:
                stopped = True
                break
        except Exception as exc:
            failures.append({"qid": qid, "query": query, "error": f"{type(exc).__name__}: {exc}"})

    if failure_log_path is not None and failures:
        p = Path(failure_log_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8") as fh:
            for item in failures:
                fh.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    return BatchResult(
        total=total,
        cache_hits=cache_hits,
        pending=pending,
        generated=generated,
        estimated_tokens=est_tokens,
        estimated_cost_usd=est_cost,
        actual_cost_usd=actual_cost,
        stopped_for_budget=stopped,
        failures=failures,
    )
