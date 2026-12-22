"""`demo` 子命令：Web demo（T03-01～T03-05；D-29 Streamlit）。負責人：A。

設計見 plans/T03-demo.md。本檔分三層：
- **設定與查詢服務**（不 import streamlit，可直接 unittest）：`DemoSettings`／`load_settings` 讀 `[demo]`；
  `SearchService` 持有引擎、queries、qrels。
- **UI** `app()`：Streamlit 腳本本體（`streamlit run src/qe_ir/web.py` 會以 `__main__` 執行本檔並呼叫它）；
  測試以 `streamlit.testing.v1.AppTest.from_function` 執行。
- **子命令** `run()`：`uv run python src/main.py demo` → 以子程序執行 `python -m streamlit run`。
"""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":  # streamlit run src/qe_ir/web.py：讓 `qe_ir` 可匯入，並移除 streamlit 加入的本檔目錄
    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parent))

import argparse
import importlib.util
import json
import subprocess
from dataclasses import dataclass
from typing import Any

from qe_ir import api
from qe_ir.config import CONFIG_PATH, LOCAL_CONFIG_PATH, Config, ConfigError, load_config

HELP = "Web demo（Streamlit）：同一個 query 在多個排序／QE 方法下的結果並排比較"

QE_COLUMNS = ("rocchio", "llm")
COLUMN_LABELS = {"vsm": "VSM", "bm25": "BM25", "bm25f_a": "BM25F-a", "bm25f_b": "BM25F-b",
                 "rocchio": "Rocchio", "llm": "LLM"}
ENGINES = ("stub", "index")


# ---------- 設定 ----------

@dataclass(frozen=True)
class DemoSettings:
    """`[demo]` 區段（A 維護）。"""

    engine: str               # "stub"（fixture）或 "index"（正式索引）
    columns: tuple[str, ...]  # 顯示的欄：api.MODELS 之一（不加 QE）或 rocchio／llm（以 bm25 計分）
    top_k: int                # 每欄顯示幾張卡片
    port: int


def load_settings(cfg: Config) -> DemoSettings:
    """讀並檢查 `[demo]`；不合法時 raise ConfigError（啟動時就報錯，不等到畫面）。"""
    engine = cfg.get("demo", "engine")
    if engine not in ENGINES:
        raise ConfigError(f"[demo].engine 必須是 {' 或 '.join(ENGINES)}，實際為 {engine!r}")
    columns = cfg.get("demo", "columns")
    known = api.MODELS + QE_COLUMNS
    if not columns or not all(isinstance(c, str) for c in columns):
        raise ConfigError(f"[demo].columns 必須是非空的字串清單，實際為 {columns!r}")
    unknown = [c for c in columns if c not in known]
    if unknown:
        raise ConfigError(f"[demo].columns 有未知的欄 {unknown}；可用：{', '.join(known)}")
    if len(set(columns)) != len(columns):
        raise ConfigError(f"[demo].columns 有重複的欄：{columns!r}")
    top_k = cfg.get("demo", "top_k")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ConfigError(f"[demo].top_k 必須是 ≥ 1 的整數，實際為 {top_k!r}")
    return DemoSettings(engine, tuple(columns), top_k, int(cfg.get("demo", "port")))


def demo_config(overrides: dict[str, Any] | None = None, use_local: bool = True) -> Config:
    """config.toml（`use_local` 時加上 config.local.toml），再以 overrides 覆寫 `[demo]` 的鍵（測試用）。"""
    cfg = load_config(CONFIG_PATH, LOCAL_CONFIG_PATH if use_local else None)
    if overrides:
        cfg.data.setdefault("demo", {}).update(overrides)
    return cfg


@dataclass(frozen=True)
class ColumnResult:
    """一欄的結果：`ranked` 為完整名次（最多 `[output] depth` 筆），畫面只顯示前 top_k 筆。

    status：ok（有結果或零結果）、error（該欄失敗，`error` 為簡短訊息）、pending（尚未實作的欄）。
    """

    column: str
    status: str
    ranked: tuple[tuple[str, float], ...] = ()
    error: str | None = None


def rank_index(results: dict[str, ColumnResult]) -> dict[str, dict[str, int]]:
    """欄 → docid → 名次（1 起算）；只含 status = ok 的欄。"""
    return {col: {docid: i for i, (docid, _) in enumerate(r.ranked, 1)}
            for col, r in results.items() if r.status == "ok"}


def cross_ranks(docid: str, results: dict[str, ColumnResult], exclude: str) -> list[tuple[str, str]]:
    """文件在其他欄的名次：[(欄, "#5" | "—" | "✕")]；—＝該欄沒有檢索到（分數 0 或超過深度），✕＝該欄失敗。

    依欄位清單的順序；尚未實作（pending）的欄不列出。
    """
    index = rank_index(results)
    out = []
    for col, r in results.items():
        if col == exclude or r.status == "pending":
            continue
        if r.status == "error":
            out.append((col, "✕"))
        else:
            rank = index[col].get(docid)
            out.append((col, f"#{rank}" if rank is not None else "—"))
    return out


def format_cross_ranks(pairs: list[tuple[str, str]]) -> str:
    """[(bm25f_b, "#5"), (rocchio, "—")] → "BM25F-b #5｜Rocchio —"。"""
    return "｜".join(f"{COLUMN_LABELS[col]} {mark}" for col, mark in pairs)


_MD_SPECIAL = set("\\`*_{}[]<>()#+-.!|$~")


def md_escape(text: str) -> str:
    """商品原文放進 Markdown 前跳脫特殊字元（例如 `$` 會被當成 LaTeX、`*` 會變粗體）。"""
    return "".join("\\" + ch if ch in _MD_SPECIAL else ch for ch in text)


def normalize_query(text: str) -> str:
    """比對 WANDS query 用：去頭尾與多餘空白、轉小寫（不是斷詞，斷詞一律走 analyze）。"""
    return " ".join(text.split()).lower()


# ---------- 查詢服務 ----------

class SearchService:
    """demo 的後端：引擎、queries、qrels；UI 只透過它取資料。"""

    def __init__(self, engine: api.Engine, queries: list[dict[str, str]],
                 qrels: dict[str, dict[str, int]], settings: DemoSettings, depth: int) -> None:
        """depth：每欄算到第幾名（`[output] depth`，與 run 檔相同）；跨欄名次與 nDCG 用完整名次。"""
        self.engine = engine
        self.depth = depth
        self.queries = queries
        self.qrels = qrels
        self.settings = settings
        self._qid_by_text: dict[str, str] = {}
        for q in queries:  # 文字相同時取第一個 qid（WANDS 480 個 query 沒有重複）
            self._qid_by_text.setdefault(normalize_query(q["query"]), q["qid"])

    @classmethod
    def from_config(cls, cfg: Config) -> "SearchService":
        """stub → fixture 的 corpus／queries／qrels；index → 正式索引與 `[data] processed_dir`。"""
        from qe_ir import data, evaluate

        settings = load_settings(cfg)
        engine = api.open_engine(settings.engine, cfg=cfg)
        if settings.engine == "stub":
            data_dir = cfg.path("paths", "fixtures_dir") / "processed"
        else:
            data_dir = cfg.path("data", "processed_dir")
        queries = data.read_queries(data_dir / "queries.tsv")
        qrels = evaluate.load_qrels_dict(data_dir / "qrels.tsv")
        return cls(engine, queries, qrels, settings, int(cfg.get("output", "depth")))

    def resolve_qid(self, text: str) -> str | None:
        """自由輸入的文字等於某個 WANDS query（normalize 後）時回傳其 qid，否則 None。"""
        return self._qid_by_text.get(normalize_query(text))

    def column(self, name: str, text: str, qid: str | None) -> ColumnResult:
        """一欄的完整名次。排序模型欄＝`engine.search_text`；rocchio／llm 於第 6 步接上（目前 pending）。"""
        if name in api.MODELS:
            return ColumnResult(name, "ok", tuple(self.engine.search_text(text, name, k=self.depth)))
        return ColumnResult(name, "pending")

    def search(self, text: str, qid: str | None) -> dict[str, ColumnResult]:
        """依欄位清單逐欄計算（順序即畫面順序）。"""
        return {name: self.column(name, text, qid) for name in self.settings.columns}


# ---------- UI（Streamlit） ----------

def _load_service(overrides_json: str, use_local: bool) -> SearchService:
    return SearchService.from_config(demo_config(json.loads(overrides_json), use_local))


def app(overrides: dict[str, Any] | None = None, use_local: bool = True) -> None:
    """Streamlit 頁面。overrides 覆寫 `[demo]`（測試用：stub 引擎、欄位清單）。"""
    import streamlit as st

    st.set_page_config(page_title="QE demo", layout="wide")
    load = st.cache_resource(show_spinner="載入索引與資料…")(_load_service)
    service = load(json.dumps(overrides or {}, sort_keys=True), use_local)
    settings = service.settings

    st.title("Query expansion demo")
    with st.form("query"):
        text = st.text_input("Query", key="query_text")
        submitted = st.form_submit_button("搜尋")
    if submitted:  # 只有送出才查詢；其他互動（展開卡片等）造成的 rerun 沿用 session_state 的結果
        st.session_state.pop("active", None)
        if text.strip():
            qid = service.resolve_qid(text)
            with st.spinner("查詢中…"):
                st.session_state["active"] = (text.strip(), qid, service.search(text.strip(), qid))
        else:
            st.warning("請輸入 query")
    active = st.session_state.get("active")
    if active is None:
        return
    text, qid, results = active
    st.caption(f"「{md_escape(text)}」：" + (f"WANDS query（qid {qid}）" if qid is not None else "自由輸入"))

    for col, name in zip(st.columns(len(settings.columns), border=True), settings.columns):
        with col:
            st.subheader(COLUMN_LABELS[name])
            _render_column(st, service, results, name)


def _render_column(st: Any, service: SearchService, results: dict[str, ColumnResult], name: str) -> None:
    """一欄的卡片：標題為「#名次 商品名」與分數；展開看原始欄位；卡片下方為其他欄的名次。"""
    result = results[name]
    if result.status == "pending":
        st.caption("尚未實作")
        return
    if result.status == "error":
        st.error(result.error or "失敗")
        return
    if not result.ranked:
        st.info("無結果")
        return
    for rank, (docid, score) in enumerate(result.ranked[:service.settings.top_k], 1):
        doc = service.engine.doc(docid)
        with st.expander(f"#{rank}　{md_escape(doc['name'])}　·　{score:.4f}"):
            st.markdown(f"**class**：{md_escape(doc['class'])}  \n**category**：{md_escape(doc['category'])}")
            st.markdown(md_escape(doc["description"]))
            st.caption(f"docid {docid}")
        others = format_cross_ranks(cross_ranks(docid, results, exclude=name))
        if others:
            st.caption(others)


# ---------- 子命令 ----------

def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--port", type=int, default=None, help="覆寫 [demo].port")


def streamlit_command(port: int) -> list[str]:
    """啟動 demo 的命令：只聽 localhost（本機 demo，不查外部 IP）、不收集使用統計、不自動開瀏覽器。"""
    return [sys.executable, "-m", "streamlit", "run", str(Path(__file__).resolve()),
            "--server.address", "localhost", "--server.port", str(port), "--server.headless", "true",
            "--browser.gatherUsageStats", "false"]


def run(args: argparse.Namespace) -> int:
    """`demo` 子命令：先檢查設定（錯誤在終端機就看得到），再啟動 Streamlit。"""
    if importlib.util.find_spec("streamlit") is None:
        print("找不到 streamlit，請先執行 `uv sync`（web 分組，D-29）", file=sys.stderr)
        return 1
    try:
        settings = load_settings(demo_config())
    except ConfigError as exc:
        print(f"設定錯誤：{exc}", file=sys.stderr)
        return 2
    port = args.port if args.port is not None else settings.port
    print(f"啟動 demo：http://localhost:{port}（Ctrl+C 結束）", file=sys.stderr)
    try:
        return subprocess.call(streamlit_command(port))
    except KeyboardInterrupt:  # Ctrl+C 同時送給子程序，正常結束
        return 0


if __name__ == "__main__":
    app()
