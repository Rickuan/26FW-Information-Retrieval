"""`demo` 子命令：Web demo（T03-01～T03-05；D-29 Streamlit）。負責人：A。

設計見 plans/T03-demo.md。本檔分三層：
- **設定與查詢服務**（不 import streamlit，可直接 unittest）：`DemoSettings`／`load_settings` 讀 `[demo]`；
  `SearchService` 持有引擎、queries、qrels 與 Rocchio／LLM 欄的轉接層（`qe_ir.demo.qe_adapter.QEAdapter`）。
- **UI** `app()`：Streamlit 腳本本體（`streamlit run src/qe_ir/demo/web.py` 會以 `__main__` 執行本檔並呼叫它）；
  測試以 `streamlit.testing.v1.AppTest.from_function` 執行。
- **子命令** `run()`：`uv run python src/main.py demo` → 以子程序執行 `python -m streamlit run`。
"""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":  # streamlit run src/qe_ir/demo/web.py：讓 `qe_ir` 可匯入（src/），並移除 streamlit 加入的本檔目錄
    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _HERE]
    sys.path.insert(0, str(_HERE.parents[1]))

import argparse
import importlib.util
import json
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from qe_ir.core import api
from qe_ir.core.config import CONFIG_PATH, LOCAL_CONFIG_PATH, Config, ConfigError, load_config
from qe_ir.demo.qe_adapter import PRF_COLUMNS, QE_COLUMNS, LiveLLMError, QEAdapter, normalize_query

HELP = "Web demo（Streamlit）：同一個 query 在多個排序／QE 方法下的結果並排比較"

COLUMN_LABELS = {"vsm": "VSM", "bm25": "BM25", "bm25f_a": "BM25F-a", "bm25f_b": "BM25F-b",
                 "rocchio": "Rocchio", "rm3": "RM3", "llm": "LLM"}
ENGINES = ("stub", "index")
QE_IMPLS = ("fake", "b")
LLM_MODES = ("mock", "live")
QE_MODEL = "bm25"     # QE 欄的計分模型（與 baseline 對齊）
FAILED = ("error", "timeout", "missing", "config")  # ColumnResult.status：該欄失敗（目前只有 LLM 欄會失敗）
ORIG_COLOR, EXPANSION_COLOR = "blue", "orange"  # 原 query 詞／擴展詞（T03-03）
UNJUDGED = "未標註"
LABEL_DOTS = {"Exact": "🟢", "Partial": "🟠", "Irrelevant": "🔴", UNJUDGED: "⚪"}  # 卡片標題前的標註圓點


# ---------- 設定 ----------

@dataclass(frozen=True)
class DemoSettings:
    """`[demo]` 區段（A 維護）。"""

    engine: str               # "stub"（fixture）或 "index"（正式索引）
    columns: tuple[tuple[str, ...], ...]  # 畫面上的欄；每欄一個或多個方法（多個時欄內以下拉選單切換，第一個為預設）
    top_k: int                # 每欄顯示幾張卡片
    port: int
    qe_impl: str = "fake"     # "fake"（B merge 前的暫代品）或 "b"（B 的 prf／qe／llm 模組）
    llm: str = "mock"         # "mock"（fixture 的固定回應）或 "live"（即時呼叫）
    llm_timeout_s: float = 5.0  # 即時 LLM 單次連線的逾時（秒）；SDK 另會自動重試 2 次（最壞約 3 倍）

    @property
    def names(self) -> tuple[str, ...]:
        """所有要計算的方法（依欄序攤平）；送出時全部計算，切換欄內方法不必重算。"""
        return tuple(name for column in self.columns for name in column)


def load_settings(cfg: Config) -> DemoSettings:
    """讀並檢查 `[demo]`；不合法時 raise ConfigError（啟動時就報錯，不等到畫面）。"""
    engine = cfg.get("demo", "engine")
    if engine not in ENGINES:
        raise ConfigError(f"[demo].engine 必須是 {' 或 '.join(ENGINES)}，實際為 {engine!r}")
    columns = _parse_columns(cfg.get("demo", "columns"))
    top_k = cfg.get("demo", "top_k")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ConfigError(f"[demo].top_k 必須是 ≥ 1 的整數，實際為 {top_k!r}")
    qe_impl = cfg.get("demo", "qe_impl")
    if qe_impl not in QE_IMPLS:
        raise ConfigError(f"[demo].qe_impl 必須是 {' 或 '.join(QE_IMPLS)}，實際為 {qe_impl!r}")
    llm = cfg.get("demo", "llm")
    if llm not in LLM_MODES:
        raise ConfigError(f"[demo].llm 必須是 {' 或 '.join(LLM_MODES)}，實際為 {llm!r}")
    timeout = cfg.get("demo", "llm_timeout_s")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ConfigError(f"[demo].llm_timeout_s 必須是正數，實際為 {timeout!r}")
    return DemoSettings(engine, columns, top_k, int(cfg.get("demo", "port")), qe_impl, llm, float(timeout))


COLUMN_KINDS = {"model": "排序模型", "prf": "偽相關回饋（PRF）", "llm": "LLM"}  # 欄內下拉選單的標題


def column_kind(name: str) -> str:
    """方法的類別：model（排序模型）／prf（rocchio、rm3）／llm；可切換的欄只能放同一類。"""
    return "prf" if name in PRF_COLUMNS else "llm" if name == "llm" else "model"


def _parse_columns(raw: Any) -> tuple[tuple[str, ...], ...]:
    """`[demo] columns`：每個元素是一欄。字串＝單一方法；字串清單＝同一欄內可切換的方法（第一個為預設）。

    方法：api.MODELS（不加 QE）、PRF（rocchio／rm3）或 llm（QE 欄固定以 bm25 計分）；全部不得重複。
    同一欄只能放同一類的方法（見 `column_kind`：排序模型一類、PRF 一類）；llm 只能單獨一欄。
    """
    known = api.MODELS + QE_COLUMNS
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"[demo].columns 必須是非空清單，實際為 {raw!r}")
    columns = []
    for item in raw:
        names = [item] if isinstance(item, str) else item
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            raise ConfigError(f"[demo].columns 的每一欄必須是方法名稱或非空的名稱清單，實際為 {item!r}")
        unknown = [n for n in names if n not in known]
        if unknown:
            raise ConfigError(f"[demo].columns 有未知的方法 {unknown}；可用：{', '.join(known)}")
        if len(names) > 1 and len({column_kind(n) for n in names}) > 1:
            raise ConfigError(f"[demo].columns 中可切換的欄只能放同一類的方法（排序模型一類、rocchio／rm3 一類）：{item!r}")
        if len(names) > 1 and "llm" in names:
            raise ConfigError(f"[demo].columns 中 llm 只能單獨一欄：{item!r}")
        columns.append(tuple(names))
    flat = [n for c in columns for n in c]
    if len(set(flat)) != len(flat):
        raise ConfigError(f"[demo].columns 有重複的方法：{raw!r}")
    return tuple(columns)


def demo_config(overrides: dict[str, Any] | None = None, use_local: bool = True) -> Config:
    """config.toml（`use_local` 時加上 config.local.toml），再以 overrides 覆寫 `[demo]` 的鍵（測試用）。"""
    cfg = load_config(CONFIG_PATH, LOCAL_CONFIG_PATH if use_local else None)
    if overrides:
        cfg.data.setdefault("demo", {}).update(overrides)
    return cfg


@dataclass(frozen=True)
class ColumnResult:
    """一欄的結果：`ranked` 為完整名次（最多 `[output] depth` 筆），畫面只顯示前 top_k 筆。

    status：ok（有結果或零結果）、error／timeout（即時 LLM 失敗，可重試）、missing（WANDS query 沒有擴展檔紀錄，
    重試無效；`error` 為簡短訊息與取得方式）、config（即時 LLM 的設定問題：缺 API key 或套件，重試無效）、
    pending（尚未實作的欄）。
    model、query：實際送進 `engine.search` 的計分模型與加權 query，`explain` 用同一組才會加總等於分數。
    """

    column: str
    status: str
    ranked: tuple[tuple[str, float], ...] = ()
    error: str | None = None
    model: str | None = None
    query: dict[str, float] = field(default_factory=dict)
    orig: dict[str, float] = field(default_factory=dict)       # QE 欄：原 query 詞分布（總和 1）
    expansion: dict[str, float] = field(default_factory=dict)  # QE 欄：擴展詞分布（總和 1）
    source: str | None = None                                   # QE 欄：擴展來源（擴展檔／即時／mock）
    lam: float | None = None                                    # QE 欄：λ（final = λ·orig + (1−λ)·expansion）
    lam_from_config: bool = True


def rank_index(results: dict[str, ColumnResult]) -> dict[str, dict[str, int]]:
    """欄 → docid → 名次（1 起算）；只含 status = ok 的欄。"""
    return {col: {docid: i for i, (docid, _) in enumerate(r.ranked, 1)}
            for col, r in results.items() if r.status == "ok"}


def cross_ranks(docid: str, results: dict[str, ColumnResult], exclude: str) -> list[tuple[str, str]]:
    """文件在其他欄的名次：[(欄, "#5" | "—" | "✕")]；—＝該欄沒有檢索到（分數 0 或超過深度），✕＝該欄失敗或逾時。

    依欄位清單的順序；尚未實作（pending）的欄不列出。
    """
    index = rank_index(results)
    out = []
    for col, r in results.items():
        if col == exclude or r.status == "pending":
            continue
        if r.status in FAILED:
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


EXPLAIN_DETAILS = ("tf", "len", "avglen", "w", "tf_tilde", "idf", "doc_norm")


def explain_rows(ex: api.Explanation) -> list[dict[str, Any]]:
    """`explain()` 的拆解 → 表格列：詞、欄位、query 權重、貢獻，以及該 model 有的細節（tf、idf、len…）。"""
    present = [k for k in EXPLAIN_DETAILS if any(k in i.details for i in ex.items)]
    return [{"詞": i.term, "欄位": i.field, "w_t": i.query_weight, "貢獻": i.contribution,
             **{k: i.details.get(k) for k in present}} for i in ex.items]


def color_terms(text: str, orig: set[str], expansion: set[str]) -> str:
    """商品原文高亮（T03-03）：逐字呼叫 analyze()，有 token 是原 query 詞 → 藍，否則是擴展詞 → 橘。

    依 API.md：對商品原文呼叫 analyze() 再與 query 的詞比對，不反過來分析 query 詞。
    """
    out = []
    for word in text.split():
        tokens = set(api.analyze(word))
        color = ORIG_COLOR if tokens & orig else EXPANSION_COLOR if tokens & expansion else None
        out.append(f":{color}[{md_escape(word)}]" if color else md_escape(word))
    return " ".join(out)


def query_terms(result: ColumnResult) -> tuple[set[str], set[str]]:
    """(原 query 詞, 只出現在擴展的詞)；排序模型欄沒有擴展，原詞即 query 的詞。"""
    orig = set(result.orig) if result.source is not None else set(result.query)
    return orig, set(result.expansion) - orig


def weights_markdown(result: ColumnResult, limit: int = 15) -> str:
    """實際計分的加權 query（compose 後），依權重排序、原詞藍、擴展詞橘；超過 limit 詞時附總數。"""
    orig, _ = query_terms(result)
    items = sorted(result.query.items(), key=lambda kv: (-kv[1], kv[0]))
    shown = [f":{ORIG_COLOR if t in orig else EXPANSION_COLOR}[{md_escape(t)}] {w:.3f}" for t, w in items[:limit]]
    more = f"　…共 {len(items)} 詞" if len(items) > limit else ""
    return "　".join(shown) + more


def dot(label: str | None) -> str:
    """卡片標題最前面的標註圓點；自由輸入（label = None）不顯示，未知標籤視同未標註。"""
    return "" if label is None else LABEL_DOTS.get(label, LABEL_DOTS[UNJUDGED])


def label_legend() -> str:
    return "　".join(f"{d} {md_escape(label)}" for label, d in LABEL_DOTS.items())


# ---------- 查詢服務 ----------

class SearchService:
    """demo 的後端：引擎、queries、qrels；UI 只透過它取資料。"""

    def __init__(self, engine: api.Engine, queries: list[dict[str, str]],
                 qrels: dict[str, dict[str, int]], settings: DemoSettings, depth: int,
                 grade_labels: dict[int, str], eval_kwargs: dict[str, Any] | None = None,
                 qe: QEAdapter | None = None) -> None:
        """
        Args:
            depth: 每欄算到第幾名（`[output] depth`，與 run 檔相同）；跨欄名次與 nDCG 用完整名次。
            grade_labels: grade → 標註名稱（`[eval] grade_map` 反查，例：2 → "Exact"）。
            eval_kwargs: 傳給 B 的 `evaluate.evaluate_run`（binary_threshold、map_depth，取自 `[eval]`）。
            qe: Rocchio／LLM 欄的轉接層；欄位清單含 QE 欄時必須提供。
        """
        if qe is None and any(c in QE_COLUMNS for c in settings.names):
            raise ValueError("欄位清單含 rocchio／rm3／llm 時必須提供 QEAdapter")
        self.qe = qe
        self.engine = engine
        self.depth = depth
        self.grade_labels = dict(grade_labels)
        self.eval_kwargs = dict(eval_kwargs or {})
        self.query_by_qid = {q["qid"]: q["query"] for q in queries}
        self.queries = queries
        self.qrels = qrels
        self.settings = settings
        self._qid_by_text: dict[str, str] = {}
        for q in queries:  # 文字相同時取第一個 qid（WANDS 480 個 query 沒有重複）
            self._qid_by_text.setdefault(normalize_query(q["query"]), q["qid"])

    @classmethod
    def from_config(cls, cfg: Config) -> "SearchService":
        """stub → fixture 的 corpus／queries／qrels；index → 正式索引與 `[data] processed_dir`。"""
        from qe_ir.data import wands
        from qe_ir.evaluation import evaluate

        settings = load_settings(cfg)
        engine = api.open_engine(settings.engine, cfg=cfg)
        if settings.engine == "stub":
            data_dir = cfg.path("paths", "fixtures_dir") / "processed"
        else:
            data_dir = cfg.path("data", "processed_dir")
        queries = wands.read_queries(data_dir / "queries.tsv")
        qrels = evaluate.load_qrels_dict(data_dir / "qrels.tsv")
        grade_labels = {int(g): label for label, g in cfg.get("eval", "grade_map").items()}
        ecfg = evaluate.eval_settings(cfg)
        eval_kwargs = {"binary_threshold": int(ecfg["binary_threshold"]), "map_depth": int(ecfg["map_depth"])}
        qe = QEAdapter(engine, cfg, settings) if any(c in QE_COLUMNS for c in settings.names) else None
        return cls(engine, queries, qrels, settings, int(cfg.get("output", "depth")), grade_labels, eval_kwargs, qe)

    def resolve_qid(self, text: str) -> str | None:
        """自由輸入的文字等於某個 WANDS query（normalize 後）時回傳其 qid，否則 None。"""
        return self._qid_by_text.get(normalize_query(text))

    def label(self, qid: str | None, docid: str) -> str | None:
        """WANDS query 上文件的標註（Exact／Partial／Irrelevant／未標註）；自由輸入回傳 None。"""
        if qid is None:
            return None
        grade = self.qrels.get(qid, {}).get(docid)
        return UNJUDGED if grade is None else self.grade_labels.get(grade, str(grade))

    def has_relevant(self, qid: str) -> bool:
        return any(g > 0 for g in self.qrels.get(qid, {}).values())

    def ndcg10(self, results: dict[str, ColumnResult], qid: str | None) -> dict[str, float]:
        """各 ok 欄的 nDCG@10，以 B 的評估工具（T06-02 `evaluate_run`）用完整名次計算；自由輸入回傳 {}。"""
        from qe_ir.evaluation import evaluate

        if qid is None or qid not in self.qrels:
            return {}
        out = {}
        for col, r in results.items():
            if r.status == "ok":
                _, per_query = evaluate.evaluate_run({qid: list(r.ranked)}, {qid: self.qrels[qid]},
                                                     **self.eval_kwargs)
                out[col] = per_query["ndcg@10"][qid]
        return out

    def warm_up(self) -> None:
        """啟動時以第一個 query 完整跑一次，第一個真正的查詢才不會慢。

        一次性的初始化：ranx／numba 編譯（約 2～3 s）、各排序模型的計分陣列、`doc()` 載入 corpus。
        """
        if not self.queries:
            return
        q = self.queries[0]
        results = self.search(q["query"], q["qid"])
        self.ndcg10(results, q["qid"])
        for r in results.values():
            for docid, _ in r.ranked[:1]:
                self.engine.doc(docid)
                self.explain(r, docid)

    def column(self, name: str, text: str, qid: str | None) -> ColumnResult:
        """一欄的完整名次。排序模型欄＝`engine.search_text`；rocchio／rm3／llm 欄＝轉接層的 (orig, expansion)
        經 compose(λ) 後以 bm25 計分；LLM 欄失敗時回傳 status = error／timeout／missing／config（不 raise）。"""
        if name in api.MODELS:  # 等同 engine.search_text：以 analyze 後的原始 tf 為權重
            query = {t: float(n) for t, n in Counter(api.analyze(text)).items()}
            ranked = tuple(self.engine.search(query, name, k=self.depth)) if query else ()
            return ColumnResult(name, "ok", ranked, model=name, query=query)
        # QE 欄：轉接層取 (orig, expansion) → compose(λ) → 以 bm25 計分（與 baseline 對齊）
        if name in PRF_COLUMNS:
            exp = self.qe.prf(name, text, qid)
        else:
            try:
                exp = self.qe.llm(text, qid)
            except LiveLLMError as exc:  # 只有這一欄失敗；其他欄照常
                return ColumnResult(name, exc.kind, error=exc.message, source=self.qe.llm_source())
        lam, lam_from_config = self.qe.lam(name)
        final = self.qe.compose(exp.orig, exp.expansion, lam)
        ranked = tuple(self.engine.search(final, QE_MODEL, k=self.depth)) if final else ()
        return ColumnResult(name, "ok", ranked, model=QE_MODEL, query=final, orig=exp.orig,
                            expansion=exp.expansion, source=exp.source, lam=lam, lam_from_config=lam_from_config)

    def explain(self, result: ColumnResult, docid: str) -> api.Explanation:
        """該欄某文件的分數拆解（同一個加權 query 與 model，加總 = 顯示分數）。"""
        return self.engine.explain(result.query, docid, result.model)

    def search(self, text: str, qid: str | None) -> dict[str, ColumnResult]:
        """計算欄位清單中的所有方法（含欄內可切換的），畫面再依目前顯示的方法取用。"""
        return {name: self.column(name, text, qid) for name in self.settings.names}


# ---------- UI（Streamlit） ----------

def _load_service(overrides_json: str, use_local: bool) -> SearchService:
    service = SearchService.from_config(demo_config(json.loads(overrides_json), use_local))
    service.warm_up()
    return service


def app(overrides: dict[str, Any] | None = None, use_local: bool = True) -> None:
    """Streamlit 頁面。overrides 覆寫 `[demo]`（測試用：stub 引擎、欄位清單）。"""
    import streamlit as st

    st.set_page_config(page_title="QE demo", layout="wide")
    load = st.cache_resource(show_spinner="載入索引與資料…")(_load_service)
    service = load(json.dumps(overrides or {}, sort_keys=True), use_local)
    settings = service.settings

    st.title("Query expansion demo")
    st.selectbox("WANDS query（選取後直接查詢）", [None, *service.query_by_qid], key="wands_qid",
                 format_func=lambda q: "—" if q is None else f"{q}　{service.query_by_qid[q]}",
                 on_change=_on_select_query, args=(service.query_by_qid,))
    with st.form("query"):
        text = st.text_input("Query", key="query_text")
        submitted = st.form_submit_button("搜尋", on_click=_on_manual_submit)
    submitted = submitted or st.session_state.pop("select_submit", False)
    if submitted:  # 只有送出（或選取 WANDS query）才查詢；其他互動（展開卡片等）造成的 rerun 沿用 session_state 的結果
        st.session_state.pop("active", None)
        if text.strip():
            qid = service.resolve_qid(text)
            with st.spinner("查詢中…"):
                results = service.search(text.strip(), qid)
                st.session_state["active"] = (text.strip(), qid, results, service.ndcg10(results, qid))
        else:
            st.warning("請輸入 query")
    active = st.session_state.get("active")
    if active is None:
        return
    text, qid, results, ndcg = active
    legend = f"　:{ORIG_COLOR}[原 query 詞]　:{EXPANSION_COLOR}[擴展詞]"
    if qid is not None:
        legend += f"　｜　{label_legend()}"
    st.caption(f"「{md_escape(text)}」：" + (f"WANDS query（qid {qid}）" if qid is not None else "自由輸入") + legend)
    if qid is not None and not service.has_relevant(qid):
        st.caption("此 query 在 qrels 中沒有任何相關文件，nDCG@10 一律為 0")

    containers = st.columns(len(settings.columns), border=True)
    shown = []  # 目前顯示的方法（每欄一個）；跨欄名次與 nDCG 只看這幾欄
    for i, (col, options) in enumerate(zip(containers, settings.columns)):
        with col:
            if len(options) > 1:  # 欄內切換：只換顯示的結果，不重新查詢
                shown.append(st.selectbox(COLUMN_KINDS[column_kind(options[0])], options, key=f"column_{i}",
                                          format_func=COLUMN_LABELS.get))
            else:
                shown.append(options[0])
    shown_results = {name: results[name] for name in shown}
    for col, name in zip(containers, shown):
        with col:
            st.subheader(COLUMN_LABELS[name])
            r = results[name]
            if r.source is not None and r.status == "ok":
                lam = f"λ = {r.lam:g}" if r.lam_from_config else f"λ 未定（暫用 {r.lam:g}）"
                st.caption(f"來源：{md_escape(r.source)}　{lam}")
            if r.status == "ok" and r.query:
                st.caption(weights_markdown(r))
            if name in ndcg:
                st.markdown(f"**nDCG@10** {ndcg[name]:.4f}")
            _render_column(st, service, shown_results, name, qid)


def _render_explain(st: Any, ex: api.Explanation, score: float) -> None:
    """展開卡片內的分數拆解表與加總檢查（T03-04）。"""
    st.markdown(f"**分數拆解**（{COLUMN_LABELS[ex.model]}）")
    st.dataframe(explain_rows(ex), hide_index=True)
    total = ex.total()
    st.caption(f"各項加總 {total:.6f}；顯示分數 {score:.6f}")
    if abs(total - score) > 1e-6:
        st.warning("拆解加總與分數不一致")
    if ex.model == "bm25f_a":
        st.caption("BM25F-a 先合併各欄位 tf 再飽和，各欄位的貢獻依其對 tf̃ 的比例分配（API.md `explain`）")


def _on_manual_submit() -> None:
    """手動送出：下拉選單重設為未選取，下一次選取任何 WANDS query（包括剛才選過的）都會觸發查詢。"""
    import streamlit as st

    st.session_state["wands_qid"] = None


def _on_select_query(query_by_qid: dict[str, str]) -> None:
    """選取 WANDS query：把文字填入輸入框並立即查詢（輸入框之後仍可自由修改）。"""
    import streamlit as st

    qid = st.session_state.get("wands_qid")
    if qid is not None:
        st.session_state["query_text"] = query_by_qid[qid]
        st.session_state["select_submit"] = True


def _render_column(st: Any, service: SearchService, results: dict[str, ColumnResult], name: str,
                   qid: str | None) -> None:
    """一欄的卡片：標題為「標註圓點 #名次 商品名 · 分數」；展開看原始欄位、其他欄的名次與分數拆解。

    results 只含目前顯示的欄，跨欄名次依此計算。
    """
    result = results[name]
    if result.status == "pending":
        st.caption("尚未實作")
        return
    if result.status == "missing":  # 缺擴展檔或缺紀錄：重試無效，只說明取得方式（訊息內已含）
        st.error(f"{COLUMN_LABELS[name]} 沒有擴展檔資料：{result.error or ''}", icon="⚠️")
        st.caption("其他欄不受影響。WANDS query 只讀擴展檔（CONTRACTS §9-7）；放好擴展檔後重新啟動 demo。")
        return
    if result.status == "config":  # 缺 API key／套件：設定問題，重試無效（訊息內已含設定方式）
        st.warning(f"{COLUMN_LABELS[name]} 無法即時呼叫：{result.error or ''}", icon="🔑")
        st.caption("其他欄不受影響。這是設定問題，重試無效；設定完成後重新啟動 demo。")
        return
    if result.status in FAILED:
        what = "逾時" if result.status == "timeout" else "失敗"
        st.error(f"{COLUMN_LABELS[name]} {what}：{result.error or ''}", icon="⚠️")
        st.caption("其他欄不受影響；再按一次「搜尋」重試。失敗的結果不寫入任何快取。")
        return
    if not result.ranked:
        st.info("無結果")
        return
    orig, expansion = query_terms(result)
    for rank, (docid, score) in enumerate(result.ranked[:service.settings.top_k], 1):
        doc = service.engine.doc(docid)
        mark = dot(service.label(qid, docid))
        title = f"#{rank}　{color_terms(doc['name'], orig, expansion)}　·　{score:.4f}"
        with st.expander(f"{mark} {title}" if mark else title):
            st.markdown(f"**class**：{md_escape(doc['class'])}  \n**category**：{md_escape(doc['category'])}")
            st.markdown(md_escape(doc["description"]) if doc["description"].strip() else "（無描述）")
            others = format_cross_ranks(cross_ranks(docid, results, exclude=name))
            st.caption(f"docid {docid}" + (f"　｜　其他欄：{others}" if others else ""))
            _render_explain(st, service.explain(result, docid), score)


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
