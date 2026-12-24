"""Web demo 的 QE 轉接層（T03-01；plans/T03-demo.md §4）。負責人：A。

Rocchio／LLM 欄的 `(orig, expansion)` 來源：WANDS query 讀評估用擴展檔，自由輸入即時產生。
介面對齊成員 B 分支 38526d2 的寫法；由 `[demo] qe_impl` 選擇實作：
- `FakeB`：B merge 前的暫代品（CONTRACTS §8 的替代品：Rocchio stub、fixture 假擴展檔、Mock LLM）。
- `RealB`：B 的 `qe_ir.expansion.prf`／`qe_ir.expansion.qe`／`qe_ir.expansion.llm`（T05 已 merge；J2 起 config 預設使用）。
web.py（UI 與查詢服務）只透過 `QEAdapter` 取用，不直接 import B 的模組。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from qe_ir.core import api
from qe_ir.core.config import Config, ConfigError

if TYPE_CHECKING:  # 只供型別標註；web.py 在執行期匯入本模組，避免循環匯入
    from qe_ir.demo.web import DemoSettings

PRF_COLUMNS = ("rocchio", "rm3")  # 偽相關回饋：WANDS query 讀擴展檔，自由輸入（或缺擴展檔）即時計算
QE_COLUMNS = (*PRF_COLUMNS, "llm")
DEFAULT_LAMBDA = 0.5  # [qe] lambda_* 缺值時的 fallback（config.toml 已有 D-19～D-21 定值），畫面標示「λ 未定」
DEMO_CACHE_MARKER = "llm_demo"  # demo 快取目錄必須含此層（CONTRACTS §9-7；同 B 的 llm.DEMO_CACHE_MARKER）
MOCK_PROMPT = "{query}"         # mock 模式的 prompt：Mock LLM 以 query 文字查固定回應
# 擴展檔不存在時的取得方式（output/ 不進版控，D-05；新 clone 的 repo 沒有這些檔）
EXPANSION_HOWTO = {
    "rocchio": "uv run python src/main.py qe rocchio",
    "rm3": "uv run python src/main.py qe rm3",
    "llm": "向成員 B 取得正式快取放到 output/cache/llm/，再執行 "
           "uv run python src/main.py qe llm-generate --postprocess-only（只讀快取，不呼叫 API）",
}


class LiveLLMError(Exception):
    """LLM 欄無法產生結果（kind = "timeout"／"error"：即時 LLM 失敗；"missing"：見 MissingExpansionError）；
    message 已去除 API key，可直接顯示。"""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


class LLMSetupError(LiveLLMError):
    """即時 LLM 的設定問題（缺 API key、缺 openai 套件）：kind = "config"，重試無效；只影響自由輸入的 LLM 欄，
    WANDS query（讀擴展檔）與 demo 快取命中的自由輸入不受影響。"""

    def __init__(self, message: str) -> None:
        super().__init__("config", message)


LLM_SETUP_HOWTO = "設定方式見 README 的「Web demo › 即時 LLM」"


def _has_openai() -> bool:
    """openai 套件是否已安裝（web 分組已包含；測試以 mock 取代本函式模擬缺套件）。"""
    return importlib.util.find_spec("openai") is not None


class MissingExpansionError(LiveLLMError):
    """WANDS query 在 LLM 擴展檔中沒有紀錄（檔案不存在，或檔中沒有這個 query）：不改為即時呼叫
    （CONTRACTS §9-7，mock／live 皆同），只讓 LLM 欄顯示錯誤與取得方式（kind = "missing"，重試無效）。"""

    def __init__(self, message: str) -> None:
        super().__init__("missing", message)


def describe_failure(exc: BaseException, secrets: tuple[str, ...] = ()) -> LiveLLMError:
    """例外 → LiveLLMError：逾時（TimeoutError 或名稱含 Timeout，如 openai.APITimeoutError）另行分類；
    訊息只留型別與前 200 字，並遮蔽 secrets（API key），不含堆疊。"""
    kind = "timeout" if isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__ else "error"
    text = str(exc)
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    text = text if len(text) <= 200 else text[:200] + "…"
    return LiveLLMError(kind, f"{type(exc).__name__}: {text}" if text else type(exc).__name__)


def normalize_query(text: str) -> str:
    """比對 WANDS query 用：去頭尾與多餘空白、轉小寫（不是斷詞，斷詞一律走 analyze）。"""
    return " ".join(text.split()).lower()


# ---------- 轉接層（QE 方法；介面對齊 B 分支 38526d2，見 plans/T03-demo.md §4） ----------

def normalize_dist(weights: dict[str, float]) -> dict[str, float]:
    """去掉非正權重後正規化為總和 1（暫代品用；B 的 `llm.normalize_weights` 另有 6 位小數與 top-N）。"""
    positive = {t: float(w) for t, w in weights.items() if w > 0}
    total = sum(positive.values())
    return {t: w / total for t, w in sorted(positive.items())} if total > 0 else {}


def _render_prompt(template: str, query: str) -> str:
    """同 B 的 `llm.render_prompt`：去掉 `#` 開頭的註解行，代入 `{query}`。"""
    body = "\n".join(line for line in template.splitlines() if not line.startswith("#")).strip()
    return body.replace("{query}", query)


@dataclass(frozen=True)
class _MockResponse:
    text: str


class _FakeMockLLMClient:
    """B 的 `llm.MockLLMClient` 暫代品：`from_fixture(path)`、`generate(model, prompt, params)` → 有 `.text` 的回應。"""

    def __init__(self, responses: dict[str, str], *, failures: dict[str, list[BaseException]] | None = None,
                 default_response: str = "") -> None:
        self.responses = dict(responses)
        self.failures = {k: list(v) for k, v in (failures or {}).items()}  # 同 B：key 命中時依序 raise
        self.default_response = default_response
        self.calls: list[tuple[str, str]] = []

    @classmethod
    def from_fixture(cls, path: Path | str, **kwargs: Any) -> "_FakeMockLLMClient":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")).get("responses", {}), **kwargs)

    def generate(self, model: str, prompt: str, params: dict[str, Any] | None = None) -> _MockResponse:
        self.calls.append((model, prompt))
        for key, excs in self.failures.items():
            if (key == prompt or key in prompt) and excs:
                raise excs.pop(0)
        if prompt in self.responses:  # 與 B 相同：完全相符優先，否則 key 為 prompt 的子字串
            return _MockResponse(self.responses[prompt])
        for key, text in self.responses.items():
            if key in prompt:
                return _MockResponse(text)
        return _MockResponse(self.default_response)


class _FakeRocchioExpander:
    """B 的 `prf.RocchioExpander` 暫代品（CONTRACTS §8：expansion = orig）。"""

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    @classmethod
    def from_config(cls, engine: Any, cfg: Config) -> "_FakeRocchioExpander":
        return cls(engine)

    def expand(self, query: str, *, nonrel_docids: tuple[str, ...] = ()) -> tuple[dict[str, float], dict[str, float]]:
        orig = normalize_dist(dict(Counter(api.analyze(query))))
        return orig, dict(orig)


class FakeB:
    """成員 B 尚未 merge 時的暫代品（`[demo] qe_impl = "fake"`）；方法名稱與簽名同 `RealB`。"""

    @staticmethod
    def rocchio_expander(engine: Any, cfg: Config) -> Any:
        return _FakeRocchioExpander.from_config(engine, cfg)

    @staticmethod
    def rm3_expander(engine: Any, cfg: Config) -> Any:
        """B 的 `prf.RM3Expander` 暫代品：與 Rocchio 暫代品相同（expansion = orig）。"""
        return _FakeRocchioExpander.from_config(engine, cfg)

    @staticmethod
    def load_expansions_jsonl(path: Path | str, *, expected_analyzer_ver: str | None = None) -> list[dict[str, Any]]:
        """同 B 的 `qe.load_expansions_jsonl`：拒讀 `llm_demo` 路徑、null qid 與 analyzer_ver 不符的紀錄。"""
        path = Path(path)
        if "llm_demo" in path.parts:
            raise ValueError(f"評估用擴展檔不得指向 demo 快取：{path}")
        records = []
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("qid") is None:
                raise ValueError(f"{path}:{n} 的 qid 為 null（demo 專用紀錄）")
            ver = (rec.get("meta") or {}).get("analyzer_ver")
            if expected_analyzer_ver is not None and ver != expected_analyzer_ver:
                raise ValueError(f"{path}:{n} 的 analyzer_ver {ver!r} 與 {expected_analyzer_ver!r} 不符，擴展檔已失效")
            records.append(rec)
        return records

    @staticmethod
    def compose(orig: dict[str, float], expansion: dict[str, float], lam: float) -> dict[str, float]:
        """同 B 的 `qe.compose`：final = λ·orig + (1−λ)·expansion；任一邊為空時回傳另一邊。"""
        if isinstance(lam, bool) or not isinstance(lam, (int, float)) or not 0.0 <= lam <= 1.0:
            raise ValueError(f"lam 必須在 [0, 1]：{lam!r}")
        orig = {t: float(w) for t, w in orig.items() if w > 0}
        expansion = {t: float(w) for t, w in expansion.items() if w > 0}
        if not expansion or not orig:
            return dict(sorted((orig or expansion).items()))
        merged = {t: lam * orig.get(t, 0.0) + (1 - lam) * expansion.get(t, 0.0) for t in set(orig) | set(expansion)}
        return dict(sorted((t, w) for t, w in merged.items() if w > 0))

    @staticmethod
    def mock_llm_client(path: Path | str, **kwargs: Any) -> Any:
        return _FakeMockLLMClient.from_fixture(path, **kwargs)

    @staticmethod
    def live_llm_client(cfg: Config, timeout: float) -> tuple[Any, tuple[str, ...]]:
        """暫代品沒有真的 LLM：在 LLM 欄顯示為錯誤（不影響其他欄）。"""
        raise RuntimeError('qe_impl = "fake" 沒有即時 LLM；請改用 [demo] llm = "mock"，或待 B merge 後改 qe_impl = "b"')

    @staticmethod
    def load_prompt(path: Path | str) -> tuple[str, str]:
        """live 模式先讀 prompt（查 demo 快取需要），所以這裡就要回報「沒有即時 LLM」。"""
        raise RuntimeError('qe_impl = "fake" 沒有即時 LLM（不讀 prompt 檔）；請改用 [demo] llm = "mock"，'
                           '或待 B merge 後改 qe_impl = "b"')

    @staticmethod
    def expand_query_live_for_demo(query: str, client: Any, *, model: str, prompt_template: str,
                                   prompt_ver: str = "v1", demo_cache_dir: Path | str = "output/cache/llm_demo",
                                   params: dict[str, Any] | None = None, keywords_weight: float = 0.6,
                                   top_n: int | None = None, max_retries: int = 1) -> dict[str, Any]:
        """同 B 的 `llm.expand_query_live_for_demo` 簽名；回傳 CONTRACTS §3 紀錄（qid=None）。

        - 快取隔離同 B：`demo_cache_dir` 必須含 `llm_demo` 層，否則 ValueError；不讀快取，每次都呼叫；
          **只在呼叫成功後**寫入一個 json（key = sha256(model, prompt, params)，不含 API key）；不碰正式快取。
        - 暫代的後處理：expansion = 對 raw 呼叫一次 analyze() 後正規化（與 fixture 的 llm 擴展檔一致）；
          B 的版本另將 keywords／pseudo_doc 分開後以 keywords_weight 混合。
        """
        cache_dir = Path(demo_cache_dir)
        if DEMO_CACHE_MARKER not in cache_dir.parts:
            raise ValueError(f"demo 即時 LLM 只能寫入含 {DEMO_CACHE_MARKER!r} 的目錄：{cache_dir}")
        prompt = _render_prompt(prompt_template, query)
        raw = client.generate(model, prompt, params).text
        payload, key = FakeB._cache_entry(model, prompt, params)
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / f"{key}.json").write_text(json.dumps(
            {**payload, "key": key, "text": raw, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")},
            ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        return FakeB._record(query, raw, model=model, params=params, prompt_ver=prompt_ver)

    @staticmethod
    def load_demo_cache(query: str, *, model: str, prompt_template: str, demo_cache_dir: Path | str,
                        prompt_ver: str = "v1", params: dict[str, Any] | None = None,
                        **_ignored: Any) -> dict[str, Any] | None:
        """同 `RealB.load_demo_cache`：以與上方寫入相同的 key 讀 demo 快取，命中回傳紀錄，未命中回傳 None。"""
        _, key = FakeB._cache_entry(model, _render_prompt(prompt_template, query), params)
        path = Path(demo_cache_dir) / f"{key}.json"
        if not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))["text"]
        return FakeB._record(query, raw, model=model, params=params, prompt_ver=prompt_ver)

    @staticmethod
    def _cache_entry(model: str, prompt: str, params: dict[str, Any] | None) -> tuple[dict[str, Any], str]:
        """同 B 的 `llm.cache_key`：key = sha256(model, prompt, params)。"""
        payload = {"model": model, "params": dict(params or {}), "prompt": prompt}
        return payload, hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

    @staticmethod
    def _record(query: str, raw: str, *, model: str, params: dict[str, Any] | None, prompt_ver: str) -> dict[str, Any]:
        return {"qid": None, "query": query, "method": "llm",
                "orig": normalize_dist(dict(Counter(api.analyze(query)))),
                "expansion": normalize_dist(dict(Counter(api.analyze(raw)))), "raw": raw,
                "meta": {"analyzer_ver": api.analyzer_ver(), "params": dict(params or {}), "model": model,
                         "prompt_ver": prompt_ver}}


class RealB:
    """成員 B 的實作（`[demo] qe_impl = "b"`）：T05 已 merge，由 RealBTest 以 fixture 驗證（J2，plans/T03-demo.md）。"""

    @staticmethod
    def rocchio_expander(engine: Any, cfg: Config) -> Any:
        from qe_ir.expansion.prf import RocchioExpander

        return RocchioExpander.from_config(engine, cfg)

    @staticmethod
    def rm3_expander(engine: Any, cfg: Config) -> Any:
        """B 的 `RM3Expander`（`[qe] rm3_fb_docs`、`rm3_fb_terms`、`feedback_model`；D-21）。"""
        from qe_ir.expansion.prf import RM3Expander

        return RM3Expander.from_config(engine, cfg)

    @staticmethod
    def load_expansions_jsonl(path: Path | str, *, expected_analyzer_ver: str | None = None) -> list[dict[str, Any]]:
        from qe_ir.expansion.qe import load_expansions_jsonl

        return load_expansions_jsonl(path, expected_analyzer_ver=expected_analyzer_ver)

    @staticmethod
    def compose(orig: dict[str, float], expansion: dict[str, float], lam: float) -> dict[str, float]:
        from qe_ir.expansion.qe import compose

        return compose(orig, expansion, lam)

    @staticmethod
    def mock_llm_client(path: Path | str, **kwargs: Any) -> Any:
        from qe_ir.expansion.llm import MockLLMClient

        return MockLLMClient.from_fixture(path, **kwargs)

    @staticmethod
    def live_llm_client(cfg: Config, timeout: float) -> tuple[Any, tuple[str, ...]]:
        """B 的 OpenAI 相容 client，單次連線逾時 = `[demo] llm_timeout_s`；回傳 (client, 需遮蔽的 secrets)。

        B 的 client 未設定 SDK 的 max_retries，openai SDK 失敗時會自動重試 2 次，最壞等待約 3 × llm_timeout_s
        （plans/T03-demo.md §5：以縮短單次逾時取代修改 B 的 llm.py，保留重試帶來的容錯）。

        缺 openai 套件，或 B 的 `resolve_api_key` 找不到 key（raise RuntimeError）→ LLMSetupError（設定問題，
        只在 LLM 欄顯示說明，不提示重試）。
        """
        if not _has_openai():
            raise LLMSetupError("缺少 openai 套件，自由輸入無法使用 LLM 擴展；WANDS query 讀擴展檔，不受影響。"
                                f"請執行 uv sync（web 分組已包含 openai）；{LLM_SETUP_HOWTO}")
        from qe_ir.expansion.llm import OpenAICompatClient, resolve_api_key

        try:
            key = resolve_api_key(cfg)
        except RuntimeError:
            env = cfg.get("llm", "api_key_env", "LLM_API_KEY") or "LLM_API_KEY"
            raise LLMSetupError(f"未設定 API key（環境變數 {env}，或 config.local.toml 的 [llm] api_key），"
                                f"自由輸入無法使用 LLM 擴展；WANDS query 讀擴展檔，不受影響。{LLM_SETUP_HOWTO}") from None
        return OpenAICompatClient(key, base_url=str(cfg.get("llm", "base_url")), timeout=timeout), (key,)

    @staticmethod
    def load_prompt(path: Path | str) -> tuple[str, str]:
        """(prompt 範本, prompt_ver)；用 B 的 `load_prompt_template`、`extract_prompt_ver`。"""
        from qe_ir.expansion.llm import extract_prompt_ver, load_prompt_template

        template = load_prompt_template(path)
        return template, extract_prompt_ver(template)

    @staticmethod
    def expand_query_live_for_demo(query: str, client: Any, **kwargs: Any) -> dict[str, Any]:
        from qe_ir.expansion.llm import expand_query_live_for_demo

        return expand_query_live_for_demo(query, client, **kwargs)

    @staticmethod
    def load_demo_cache(query: str, *, model: str, prompt_template: str, demo_cache_dir: Path | str,
                        prompt_ver: str = "v1", params: dict[str, Any] | None = None,
                        keywords_weight: float = 0.6, top_n: int | None = None,
                        **_ignored: Any) -> dict[str, Any] | None:
        """讀 B 的 `expand_query_live_for_demo` 寫入的 demo 快取；參數同該函式（多餘的如 max_retries 忽略）。

        key 與讀取都用 B 的函式（`render_prompt` → `cache_key(model, prompt, params)` → `DiskCache.get`），
        紀錄用 B 的 `build_expansion_record`（與即時呼叫相同的後處理）；未命中回傳 None。
        只供 demo 的自由輸入使用；評估流程不經過這裡（B 的評估路徑另以 `ensure_not_demo_cache` 擋 llm_demo）。
        """
        from qe_ir.expansion.llm import DiskCache, build_expansion_record, cache_key, render_prompt

        params_dict = dict(params or {})
        key = cache_key(model, render_prompt(prompt_template, query), params_dict)
        cached = DiskCache(demo_cache_dir, allow_demo=True).get(key)
        if cached is None:
            return None
        return build_expansion_record(None, query, cached.text, model=model, prompt_ver=prompt_ver,
                                      keywords_weight=keywords_weight,
                                      params={**params_dict, "keywords_weight": keywords_weight}, top_n=top_n)


@dataclass(frozen=True)
class Expansion:
    """轉接層的統一輸出：`(orig, expansion)` 加上來源，供 composer 與畫面使用。"""

    orig: dict[str, float]
    expansion: dict[str, float]
    source: str


class QEAdapter:
    """Rocchio／RM3／LLM 欄的擴展：WANDS query 讀評估用擴展檔，自由輸入即時產生（PRF 的 `expand()`、LLM）。

    UI 與查詢服務只呼叫本類別，不直接 import B 的模組；實作由 `[demo] qe_impl` 選 FakeB 或 RealB。
    即時 LLM（自由輸入）：`[demo] llm = "mock"` 用 fixture 固定回應，`"live"` 呼叫真的 LLM；兩者都經過
    `expand_query_live_for_demo`，成功才寫 `[demo] llm_demo_cache_dir`，正式快取（評估用）完全不碰。
    """

    def __init__(self, engine: Any, cfg: Config, settings: DemoSettings, b: Any | None = None,
                 llm_client: Any | None = None) -> None:
        """llm_client：測試注入（例如會 raise 的 Mock）；None 時依 `[demo] llm` 建立。"""
        self.engine = engine
        self.cfg = cfg
        self.settings = settings
        self.b = b if b is not None else (RealB if settings.qe_impl == "b" else FakeB)
        self.records: dict[str, dict[str, dict[str, Any]]] = {}
        self.paths: dict[str, Path] = {}    # 各方法設定的擴展檔路徑
        self.missing: dict[str, Path] = {}  # 擴展檔不存在的方法 → 設定的路徑（demo 照常啟動，見 rocchio()／llm()）
        for method in QE_COLUMNS:
            if method in settings.names:
                path = self.paths[method] = cfg.path("demo", f"{method}_expansion")
                if not path.is_file():
                    self.missing[method] = path
                    print(self._missing_notice(method), file=sys.stderr)
                    continue
                recs = self.b.load_expansions_jsonl(path, expected_analyzer_ver=engine.analyzer_ver)
                self.records[method] = {str(r["qid"]): r for r in recs}
        # PRF 方法 → B 的 expander（Rocchio／RM3；只建立欄位清單中有的）
        self._prf = {m: getattr(self.b, f"{m}_expander")(engine, cfg) for m in PRF_COLUMNS if m in settings.names}
        self._llm_client: Any = llm_client
        self._secrets: tuple[str, ...] = ()
        self.demo_cache_dir = cfg.path("demo", "llm_demo_cache_dir")
        if DEMO_CACHE_MARKER not in self.demo_cache_dir.parts:
            raise ValueError(f"[demo].llm_demo_cache_dir 必須含 {DEMO_CACHE_MARKER!r} 層：{self.demo_cache_dir}")
        # 自由輸入先查 demo 快取（同一個 query 只呼叫一次 API）；false → 每次都即時呼叫
        self.reuse_cache = cfg.get("demo", "llm_reuse_cache", True)
        if not isinstance(self.reuse_cache, bool):
            raise ConfigError(f"[demo].llm_reuse_cache 必須是 true／false，實際為 {self.reuse_cache!r}")

    def _display_path(self, method: str) -> str:
        path = self.paths[method]
        try:
            return str(path.relative_to(self.cfg.root))
        except ValueError:
            return str(path)

    def _missing_notice(self, method: str) -> str:
        """啟動時印在終端機的一行提示。"""
        if method in PRF_COLUMNS:
            label = {"rocchio": "Rocchio", "rm3": "RM3"}[method]
            return (f"[demo] 找不到 {label} 擴展檔 {self._display_path(method)}：WANDS query 的 {label} 欄改為即時計算；"
                    f"建議先執行 {EXPANSION_HOWTO[method]}")
        return (f"[demo] 找不到 LLM 擴展檔 {self._display_path(method)}：WANDS query 的 LLM 欄顯示錯誤（不即時呼叫 LLM）；"
                f"取得方式：{EXPANSION_HOWTO['llm']}")

    def missing_llm_message(self, qid: str, text: str) -> str:
        """LLM 欄的錯誤訊息（WANDS query 沒有擴展檔紀錄）：區分「擴展檔不存在」與「擴展檔中沒有這個 query」。"""
        path = self._display_path("llm")
        if "llm" in self.missing:
            what = f"缺少 LLM 擴展檔 {path}"
        else:
            what = f"LLM 擴展檔 {path} 中沒有這個 query（qid {qid}「{text}」）"
        return f"{what}；WANDS query 只讀擴展檔，不即時呼叫 LLM。取得方式：{EXPANSION_HOWTO['llm']}"

    def lam(self, method: str) -> tuple[float, bool]:
        """(λ, 是否來自 config)；`[qe] lambda_{method}` 缺值時暫用 DEFAULT_LAMBDA。"""
        value = self.cfg.get("qe", f"lambda_{method}", None)
        return (float(value), True) if value is not None else (DEFAULT_LAMBDA, False)

    def compose(self, orig: dict[str, float], expansion: dict[str, float], lam: float) -> dict[str, float]:
        return self.b.compose(orig, expansion, lam)

    def _from_file(self, method: str, text: str, qid: str | None) -> Expansion | None:
        """擴展檔中 qid 相同且 query 文字相同的紀錄（防止 fixture 擴展檔誤配到同 qid 的 WANDS query）。"""
        rec = self.records.get(method, {}).get(qid) if qid is not None else None
        if rec is None or normalize_query(rec["query"]) != normalize_query(text):
            return None
        return Expansion(dict(rec["orig"]), dict(rec["expansion"]), "擴展檔")

    def prf(self, method: str, text: str, qid: str | None) -> Expansion:
        """PRF 欄（rocchio／rm3）：WANDS query → 擴展檔；自由輸入，或擴展檔不存在時 → B 的 `expand()` 即時計算
        （來源顯示「即時」）。"""
        found = self._from_file(method, text, qid)
        if found is not None:
            return found
        orig, expansion = self._prf[method].expand(text)
        return Expansion(orig, expansion, "即時（stub：expansion = orig）" if self.settings.qe_impl == "fake" else "即時")

    def rocchio(self, text: str, qid: str | None) -> Expansion:
        return self.prf("rocchio", text, qid)

    def rm3(self, text: str, qid: str | None) -> Expansion:
        return self.prf("rm3", text, qid)

    def llm_source(self, cached: bool = False) -> str:
        suffix = "（Mock LLM）" if self.settings.llm == "mock" else ""
        if cached:
            return "demo 快取" + suffix
        return "即時（Mock LLM）" if self.settings.llm == "mock" else "即時 LLM"

    def llm(self, text: str, qid: str | None) -> Expansion:
        """WANDS query → 擴展檔（來自正式快取），沒有紀錄則該欄錯誤；自由輸入 → demo 快取，未命中才即時 LLM。

        自由輸入先以 `normalize_query` 正規化（去頭尾空白、合併空白、轉小寫）：查快取與送給 LLM 的都是正規化後的文字，
        `Red Sofa` 與 ` red  sofa ` 共用同一份快取。缺 API key／缺套件 → LLMSetupError（kind = "config"），
        demo 快取命中時不需要 client，因此不受影響。

        `[demo] llm_reuse_cache = true`（預設）時，自由輸入先以與 B 相同的 key（model、prompt、params）查
        `llm_demo_cache_dir`：命中直接使用（來源「demo 快取」），快取檔損壞或讀不出來視同未命中；
        未命中才呼叫 B 的 `expand_query_live_for_demo`（成功才寫入 demo 快取）。

        即時呼叫的任何失敗（缺 key、逾時、網路、格式）都轉成 LiveLLMError，由查詢服務只標記 LLM 欄。
        WANDS query（有 qid）在擴展檔中沒有紀錄時（檔案不存在或沒有這個 query），不論 mock／live 都不改為
        即時呼叫（CONTRACTS §9-7），raise MissingExpansionError。
        """
        found = self._from_file("llm", text, qid)
        if found is not None:
            return found
        if qid is not None:
            raise MissingExpansionError(self.missing_llm_message(qid, text))
        text = normalize_query(text)
        try:
            kwargs = self._llm_kwargs()
            cached = self._from_demo_cache(text, kwargs) if self.reuse_cache else None
            if cached is not None:
                return Expansion(dict(cached["orig"]), dict(cached["expansion"]), self.llm_source(cached=True))
            rec = self.b.expand_query_live_for_demo(text, self._client(), **kwargs)
        except LiveLLMError:  # 已分類（設定問題），訊息可直接顯示
            raise
        except Exception as exc:  # noqa: BLE001 - 即時 LLM 的任何失敗都只影響 LLM 欄
            raise describe_failure(exc, self._secrets) from None
        return Expansion(dict(rec["orig"]), dict(rec["expansion"]), self.llm_source())

    def _from_demo_cache(self, text: str, kwargs: dict[str, Any]) -> dict[str, Any] | None:
        """demo 快取命中 → 紀錄；未命中，或快取檔損壞／讀不出來（任何例外）→ None（改為即時呼叫）。"""
        try:
            return self.b.load_demo_cache(text, **kwargs)
        except Exception:  # noqa: BLE001 - 快取壞掉不能讓 demo 出錯
            return None

    def _client(self) -> Any:
        if self._llm_client is None:
            if self.settings.llm == "mock":
                self._llm_client = self.b.mock_llm_client(self.cfg.path("demo", "llm_mock_responses"))
            else:
                self._llm_client, self._secrets = self.b.live_llm_client(self.cfg, self.settings.llm_timeout_s)
        return self._llm_client

    def _llm_kwargs(self) -> dict[str, Any]:
        """傳給 `expand_query_live_for_demo` 的參數；max_retries = 0：B 的 CachedLLMClient 層不重試
        （SDK 層仍會自動重試 2 次，見 RealB.live_llm_client）。"""
        common = {"demo_cache_dir": self.demo_cache_dir, "max_retries": 0}
        if self.settings.llm == "mock":
            return {**common, "model": "mock", "prompt_template": MOCK_PROMPT, "prompt_ver": "mock"}
        template, prompt_ver = self.b.load_prompt(self.cfg.path("demo", "llm_prompt"))
        return {**common, "model": str(self.cfg.get("llm", "model")), "prompt_template": template,
                "prompt_ver": prompt_ver, "params": {"temperature": float(self.cfg.get("llm", "temperature"))},
                "keywords_weight": float(self.cfg.get("qe", "llm_keywords_weight"))}
