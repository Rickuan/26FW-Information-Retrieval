"""`rank-report` 子命令：模型比較主表、效率、消融、5-fold CV、k1/b 敏感度。負責人：A。

T04-01（plans/T04-experiments.md §1、D-35）：`rank-report models` 產生排序模型比較主表。

- 指標與顯著性**一律呼叫成員 B 的 `evaluate.py`**：`evaluate_run()`（nDCG@10、Recall@100、MAP、judged@10）、
  `evaluate_condensed()`（condensed-list 對照列）、`significance_test()`；設定由 `eval_settings()` 讀 `[eval]`。
  本模組不另寫指標或檢定。
- 在記憶體中計算，不寫 B 的 `metrics.csv`／`per_query.csv`／`summary.md`。
- baseline 為 bm25；nDCG@10、Recall@100、MAP 各自一個 family（其餘 run 對 baseline）做多重比較校正；
  judged@10 與 condensed nDCG@10 只描述、不檢定。
- 輸出 `{eval_dir}/tables/rank_models.csv`（CONTRACTS §2）與同內容的 `rank_models.md`。
- 若 B 的 `evaluate_run()` 尚未依 `api.sort_key` 處理同分（D-36），表格標為「暫定」。

T04-02（plans/T04-experiments.md §2）：`rank-report registry` 以 `runs.registry_rows()` 讀 run meta 與 B 的
`metrics.csv`（只讀），寫出 `[paths] experiments_report`（`docs/reports/experiments.md`）。`--fixture` 讀
fixture 的 run，必須以 `--out` 指定輸出位置，不覆寫正式的登錄表。

T04-05（plans/T04-experiments.md §5）：`rank-report ablation` 產生欄位消融表（**敏感度分析，不改主表**）。
bm25f_a、bm25f_b 各逐一把一個欄位的權重設為 0（其餘維持 CONTRACTS §6 固定值），與同一 model 的完整版比較；
指標與檢定同 T04-01（B 的工具；每個 model × 指標一個 Holm family，m = 5）。消融 run 由 `run --grid` 依
`[[experiments]]` 產生；`ablation_experiments()` 是消融清單的唯一定義，config 的項目須與它一致（有測試）。

T04-04（plans/T04-experiments.md §5、D-06）：`rank-report efficiency` 量測索引大小、建索引時間、四個 model 的
query 延遲（p50／p95），寫出 `efficiency.csv`（`item,value,unit`，CONTRACTS §2；只放數值）與附機器規格的
`tables/efficiency.md`。索引在記憶體中重建並存到暫存目錄，不動正式索引；延遲為暖機後重複數輪的逐 query 時間
（含 `analyze()` 斷詞）。只在同一台機器上比較（D-06）。

T04-01 的 run 清單由 `[rank_report] model_runs` 明確指定（四個排序模型各一個），不從 `[[experiments]]` 推斷。

T04-08（D-38）：`rank-report k1-sweep` 對 `[rank_report] k1_sweep_model`（bm25f_a）做 k1 一維掃描（**敏感度分析，
不改主表**；b 與欄位權重固定）。掃描 run 由網格執行器 `runs.run_grid(experiments=...)` 產生，放
`[rank_report] sensitivity_dir`（不放 runs_dir、不進 `[[experiments]]`，主表與 B 的 `eval` 都不會掃到）；指標與
檢定一律呼叫 B 的工具。報告寫到 `[paths] k1_sweep_report`。

`rank-report summary`：排序實驗摘要（`rank_summary.py`），只讀上述報表已產生的結果。

T04-06、T04-07 放棄（D-38）。

T08-03（plans/T08-results.md §1、D-41）：`rank-report results` 產生結果總表：`[rank_report] model_runs` 的 4 個排序模型
與 `qe_runs` 的 3 個 QE run。計算與 `models` 共用 `model_table()`（以 `families` 分成排序模型、QE 兩個 family，
每個指標 × family 各自做 Holm）；QE run 的 meta 須為 bm25 且 λ 等於 `[qe]` 主表值。輸出 `{eval_dir}/tables/results.{csv,md}`，
Markdown 另寫到 `[paths] results_report`（版控；不含 git hash 與時間戳，供 T08-02 重現時逐位元組比對）。

`models`、`ablation`、`efficiency` 比照辦理：未指定 `--out-dir`（且非 `--fixture`）時，Markdown 另寫到 `[paths]`
的 `models_report`、`ablation_report`、`efficiency_report`（`docs/reports/`，版控）。models 與 ablation 的附註
只列 `analyzer_ver`、不寫 git hash；efficiency 的數字隨機器與負載變動，不要求逐位元組重現。
"""

from __future__ import annotations

import csv
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from qe_ir.core import api
from qe_ir.evaluation import evaluate as ev
from qe_ir.experiments import runs as runs_mod

HELP = "排序實驗報表：models（T04-01 主表）／registry（T04-02 登錄表）／ablation（T04-05 欄位消融）／efficiency（T04-04 效率）／k1-sweep（T04-08 k1 敏感度）／results（T08-03 結果總表）／summary（排序實驗摘要）"

Ranked = list[tuple[str, float]]
TESTED_METRICS = ("ndcg@10", "recall@100", "map")  # "map" 代表 map@{map_depth}
CONDENSED = "ndcg@10_condensed"
CSV_FIELDS = ("run_name", "metric", "value", "delta", "raw_p", "adj_p", "is_sig")
RESULTS_FIELDS = ("run_name", "family", "metric", "value", "delta", "raw_p", "adj_p", "is_sig")
QE_LAMBDA_KEYS = {"rocchio": "lambda_rocchio", "rm3": "lambda_rm3", "llm": "lambda_llm"}  # 依此順序排列
MODEL_ORDER = {m: i for i, m in enumerate(("bm25", "vsm", "bm25f_a", "bm25f_b"))}


# ---------- 計算 ----------

def metric_names(map_depth: int) -> list[str]:
    """表格的指標順序：三個檢定指標、judged@10、condensed nDCG@10。"""
    return ["ndcg@10", "recall@100", f"map@{map_depth}", "judged@10", CONDENSED]


def b_ties_follow_contract() -> bool:
    """探測 B 的 `evaluate_run()` 是否依 `api.sort_key` 處理同分（D-36）。

    兩篇文件分數只差 1e-9（四捨五入 6 位後同分），契約要求 docid "10" 排在 "11" 之前。
    docid 用 2 個字元（與 fixture 相同寬度）：ranx 依 docid 字串寬度分別以 numba 編譯，換寬度會多花數秒。
    """
    means, _ = ev.evaluate_run({"q": [("11", 1.0 + 1e-9), ("10", 1.0)]}, {"q": {"10": 1, "11": 0}})
    return means["ndcg@10"] == 1.0


def _check_families(results_by_run: Mapping[str, Any], baseline: str,
                    families: Mapping[str, Sequence[str]]) -> None:
    """family 須互斥、不含 baseline，且合起來恰為全部非 baseline run。"""
    listed = [r for runs in families.values() for r in runs]
    others = sorted(r for r in results_by_run if r != baseline)
    if len(listed) != len(set(listed)) or baseline in listed or sorted(listed) != others:
        raise ValueError(f"family {dict(families)} 必須恰好分配全部非 baseline run {others}")


def model_table(
    results_by_run: Mapping[str, Mapping[str, Ranked]],
    qrels: Mapping[str, Mapping[str, int]],
    baseline: str,
    settings: Mapping[str, Any],
    seed: int,
    families: Mapping[str, Sequence[str]] | None = None,
) -> list[dict[str, Any]]:
    """回傳 CSV 列（CONTRACTS §2「排序模型比較表」「結果總表」）：每個 run × 每個指標一列。

    `settings` 為 `evaluate.eval_settings()` 的結果。baseline 列的 delta、p 值、is_sig 為 None。
    `families`（T08-03，D-41）：{family 名稱: [run...]}，每個指標 × family 各自做一次多重比較校正；列依
    baseline、各 family（依給定順序）排列，每列另有 `family` 鍵（baseline 列為 "baseline"）。
    None 時全部非 baseline run 為同一個 family `model`，列依 `sort_runs()` 排列（T04-01）。
    """
    if baseline not in results_by_run:
        raise ValueError(f"baseline {baseline!r} 不在 run 清單中")
    if families is None:
        families = {"model": [r for r in sort_runs(results_by_run) if r != baseline]}
    _check_families(results_by_run, baseline, families)
    map_depth = int(settings["map_depth"])
    kw = {"binary_threshold": int(settings["binary_threshold"]), "map_depth": map_depth}
    means: dict[str, dict[str, float]] = {}
    per_query: dict[str, dict[str, dict[str, float]]] = {}
    for name, res in results_by_run.items():
        m, pq = ev.evaluate_run(res, qrels, **kw)
        cm, _ = ev.evaluate_condensed(res, qrels, **kw)
        means[name] = {**m, CONDENSED: cm["ndcg@10"]}
        per_query[name] = pq

    sig: dict[tuple[str, str], dict[str, Any]] = {}
    for targets in families.values():
        if not targets:
            continue
        for short in TESTED_METRICS:
            metric = f"map@{map_depth}" if short == "map" else short
            rows = ev.significance_test(
                per_query[baseline][metric],
                {r: per_query[r][metric] for r in targets},
                method=str(settings["sig_test"]),
                mtc_method=str(settings["mtc_method"]),
                alpha=float(settings["alpha"]),
                seed=seed,
            )
            for row in rows:
                sig[(row["run_name"], metric)] = row

    family_of = {r: f for f, runs in families.items() for r in runs}
    out: list[dict[str, Any]] = []
    for name in [baseline, *family_of]:
        for metric in metric_names(map_depth):
            value = means[name][metric]
            row: dict[str, Any] = {"run_name": name, "family": family_of.get(name, "baseline"),
                                   "metric": metric, "value": value,
                                   "delta": None, "raw_p": None, "adj_p": None, "is_sig": None}
            if name != baseline:
                row["delta"] = value - means[baseline][metric]
                if (name, metric) in sig:
                    s = sig[(name, metric)]
                    row.update(raw_p=s["raw_p"], adj_p=s["adj_p"], is_sig=s["is_sig"])
            out.append(row)
    return out


def sort_runs(names: Sequence[str] | Mapping[str, Any]) -> list[str]:
    """依 bm25、vsm、bm25f_a、bm25f_b 的順序排列，其餘依名稱。"""
    def key(name: str) -> tuple[int, str]:
        parts = name.split("__")
        model = parts[1] if len(parts) == 4 else ""
        return MODEL_ORDER.get(model, len(MODEL_ORDER)), name
    return sorted(names, key=key)


# ---------- 輸出 ----------

def _fmt(v: Any, spec: str) -> str:
    return "" if v is None else format(v, spec)


def write_table_csv(path: Path, rows: Sequence[Mapping[str, Any]],
                    fields: Sequence[str] = CSV_FIELDS) -> Path:
    """預設 `run_name,metric,value,delta,raw_p,adj_p,is_sig`；數值 6 位小數，空值留空。

    `fields` 為 `RESULTS_FIELDS` 時多一欄 `family`（T08-03 結果總表）。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(fields)
        for r in rows:
            sig = "" if r["is_sig"] is None else str(bool(r["is_sig"])).lower()
            cells = {"run_name": r["run_name"], "family": r.get("family", ""), "metric": r["metric"],
                     "value": _fmt(r["value"], ".6f"), "delta": _fmt(r["delta"], ".6f"),
                     "raw_p": _fmt(r["raw_p"], ".6g"), "adj_p": _fmt(r["adj_p"], ".6g"), "is_sig": sig}
            w.writerow([cells[f] for f in fields])
    return path


def format_markdown(rows: Sequence[Mapping[str, Any]], *, baseline: str, settings: Mapping[str, Any],
                    n_queries: int, notes: Sequence[str] = (), provisional: bool = False) -> str:
    """報告用的 Markdown：主表（三個檢定指標 + judged@10）與 condensed-list 對照列。"""
    map_metric = f"map@{int(settings['map_depth'])}"
    by_run: dict[str, dict[str, Mapping[str, Any]]] = {}
    for r in rows:
        by_run.setdefault(r["run_name"], {})[r["metric"]] = r

    head = ["model", "run", "nDCG@10", "Δ", "adj p", "Recall@100", "Δ", "adj p",
            "MAP", "Δ", "adj p", "judged@10", "Δ judged@10"]
    lines = []
    if provisional:
        lines += ["> **暫定**：成員 B 的 `evaluate_run()` 尚未依 `api.sort_key` 處理同分文件（D-36），"
                  "修正後以同一指令重跑。", ""]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name in sort_runs(by_run):
        m = by_run[name]
        model = name.split("__")[1] if name.count("__") == 3 else name
        j = m["judged@10"]
        cells = [model + ("（baseline）" if name == baseline else ""), f"`{name}`",
                 *_cells_tested(m["ndcg@10"]), *_cells_tested(m["recall@100"]), *_cells_tested(m[map_metric]),
                 f"{j['value']:.4f}", "—" if j["delta"] is None else f"{j['delta']:+.4f}"]
        lines.append("| " + " | ".join(cells) + " |")

    lines += ["", "對照（condensed-list：移除未標註文件後重算，不檢定；結論以上表為準，偏差見附註）：", "",
              "| model | condensed nDCG@10 | Δ |", "|---|---|---|"]
    for name in sort_runs(by_run):
        c = by_run[name][CONDENSED]
        model = name.split("__")[1] if name.count("__") == 3 else name
        lines.append(f"| {model} | {c['value']:.4f} | {'—' if c['delta'] is None else format(c['delta'], '+.4f')} |")

    lines += ["", f"- n = {n_queries} 個 query（沒有結果或沒有相關文件的 query 以 0 計入）；baseline `{baseline}`。",
              f"- 檢定：{settings['sig_test']}（配對）、α = {settings['alpha']}、多重比較校正 {settings['mtc_method']}，"
              f"nDCG@10、Recall@100、MAP 各自一個 family；`*` 表示 adj p < α。judged@10 只描述、不檢定。",
              f"- 分級 nDCG@10；Recall@100、MAP 以 grade ≥ {settings['binary_threshold']} 為相關；MAP 為 {map_metric}。",
              "- 未標註文件視為不相關（CONTRACTS §9-4）；各 model 的 judged@10 不同，見上表。",
              "- condensed-list 移除未標註文件後重算，本身會偏向未標註文件較多的系統；它與標準評估的差異"
              "不能單獨歸因於標註池，只作對照。",
              *[f"- {n}" for n in notes],
              "- 由 `uv run python src/main.py rank-report models` 產生，勿手改。"]
    return "\n".join(lines) + "\n"


# ---------- 輸入 ----------

def model_runs(cfg: Any) -> list[str]:
    """T04-01 主表的 run：`[rank_report] model_runs`，四個排序模型各一個（依設定順序）。

    不從 `[[experiments]]` 推斷：消融（T04-05）等敏感度 run 也是 `qe = "none"`，推斷會混入主表並改變 Holm family。
    清單不合規（名稱不符 CONTRACTS §4、qe ≠ none、model 缺漏或重複）→ ValueError。
    """
    names = [str(n) for n in cfg.get("rank_report", "model_runs")]
    for n in names:
        runs_mod.check_run_name(n)
    models = [n.split("__")[1] for n in names]
    if any(n.split("__")[2] != "none" for n in names):
        raise ValueError(f"[rank_report] model_runs 只能放不加 QE 的 run：{names}")
    if sorted(models) != sorted(api.MODELS):
        raise ValueError(f"[rank_report] model_runs 必須是 {api.MODELS} 各一個 run，目前為 {models}")
    return names


def load_runs(paths: Sequence[Path], depth: int, *,
              with_git: bool = True) -> tuple[dict[str, dict[str, Ranked]], list[str]]:
    """讀 run 檔；回傳 (run 結果, 附註)，附註列出各 run 的 git commit 與 `analyzer_ver`（取自 meta）。

    `with_git=False`：附註只列 `analyzer_ver`（寫進版控的報告用，避免 git hash 使內容隨 commit 變動）。
    """
    results, notes = {}, []
    for p in paths:
        if not p.is_file():
            raise FileNotFoundError(f"找不到 run 檔 {p}；請先以 `run --model ...` 產生（見 README）")
        results[p.stem] = runs_mod.read_run(p, depth=depth)
        try:
            meta = runs_mod.read_meta(p)
        except (FileNotFoundError, ValueError, runs_mod.RunFormatError):
            notes.append(f"`{p.stem}`：缺少 meta")
            continue
        if not with_git:
            notes.append(f"`{p.stem}`：`analyzer_ver` {meta.get('analyzer_ver')}")
            continue
        git = meta.get("git", {})
        dirty = "+dirty" if git.get("dirty") else ""
        notes.append(f"`{p.stem}`：git {str(git.get('commit', '?'))[:7]}{dirty}、`analyzer_ver` {meta.get('analyzer_ver')}")
    return results, notes


def fixture_runs(cfg: Any) -> tuple[dict[str, dict[str, Ranked]], dict[str, dict[str, int]], list[str]]:
    """fixture：以正式引擎在記憶體中建索引，四個 model 各產生一份結果（不寫檔）。"""
    from qe_ir.data.wands import read_queries

    fx = cfg.path("paths", "fixtures_dir") / "processed"
    engine = api.open_engine("index", corpus_path=fx / "corpus.jsonl", cfg=cfg)
    queries = read_queries(fx / "queries.tsv")
    depth = int(cfg.get("output", "depth"))
    weights = cfg.get("rank", "field_weights")
    results = {}
    for model in api.MODELS:
        name = f"fixture__{model}__none__{runs_mod.default_variant(model, weights)}"
        results[name] = {q["qid"]: engine.search_text(q["query"], model, k=depth) for q in queries}
    qrels = ev.load_qrels_dict(fx / "qrels.tsv")
    return results, qrels, [f"fixture，`analyzer_ver` {engine.analyzer_ver}"]


# ---------- T08-03 結果總表 ----------

def qe_method(run_name: str) -> str:
    """run 名稱的 qe 段 → 方法（`llm_v1` → `llm`）；不是 rocchio／rm3／llm → ValueError。"""
    tag = run_name.split("__")[2]
    method = "llm" if tag.startswith("llm") else tag
    if method not in QE_LAMBDA_KEYS:
        raise ValueError(f"{run_name}：qe 段 {tag!r} 不是 {tuple(QE_LAMBDA_KEYS)} 之一")
    return method


def qe_runs(cfg: Any) -> list[str]:
    """T08-03 的 QE run：`[rank_report] qe_runs`，rocchio、rm3、llm 各一個且 model 為 bm25；依 rocchio、rm3、llm 排列。"""
    names = [str(n) for n in cfg.get("rank_report", "qe_runs")]
    for n in names:
        runs_mod.check_run_name(n)
        if n.split("__")[1] != "bm25":
            raise ValueError(f"[rank_report] qe_runs 的 model 必須是 bm25：{n}")
    methods = [qe_method(n) for n in names]
    if sorted(methods) != sorted(QE_LAMBDA_KEYS):
        raise ValueError(f"[rank_report] qe_runs 必須是 {tuple(QE_LAMBDA_KEYS)} 各一個 run，目前為 {methods}")
    order = list(QE_LAMBDA_KEYS)
    return sorted(names, key=lambda n: order.index(qe_method(n)))


def qe_lambda(cfg: Any, method: str) -> float:
    """主表 λ：`[qe] lambda_{method}`（D-19～D-21）。"""
    return float(cfg.get("qe", QE_LAMBDA_KEYS[method]))


def check_results_meta(cfg: Any, paths: Sequence[Path], qe_names: Sequence[str]) -> str:
    """核對 7 個 run 的 meta（D-41）；回傳共同的 `analyzer_ver`。

    所有 run 都要有 meta 且 `analyzer_ver` 相同；QE run 的 `extra.model` 為 bm25、`extra.qe` 為該方法、
    `extra.lambda` 等於 `[qe]` 的主表 λ；LLM run 的 config 快照中 `[llm] model`、`prompt_ver` 與目前設定相同。
    """
    vers: dict[str, str] = {}
    for p in paths:
        try:
            meta = runs_mod.read_meta(p)
        except (FileNotFoundError, ValueError, runs_mod.RunFormatError) as exc:
            raise ValueError(f"`{p.stem}` 缺少或無法讀取 meta：{exc}") from exc
        vers[p.stem] = str(meta.get("analyzer_ver"))
        if p.stem not in qe_names:
            continue
        method, extra = qe_method(p.stem), meta.get("extra") or {}
        want = qe_lambda(cfg, method)
        lam = extra.get("lambda")
        if extra.get("model") != "bm25" or extra.get("qe") != method:
            raise ValueError(f"`{p.stem}`：meta 的 model／qe 為 {extra.get('model')!r}／{extra.get('qe')!r}，"
                             f"應為 'bm25'／{method!r}")
        if not isinstance(lam, (int, float)) or abs(float(lam) - want) > 1e-9:
            raise ValueError(f"`{p.stem}`：meta 的 λ = {lam!r}，與主表 [qe] {QE_LAMBDA_KEYS[method]} = {want} 不同；"
                             "請以主表 λ 重跑（qe run）")
        if method == "llm":
            snap = (meta.get("config") or {}).get("llm") or {}
            for key in ("model", "prompt_ver"):
                if key in snap and snap[key] != cfg.get("llm", key):
                    raise ValueError(f"`{p.stem}`：產生時的 [llm] {key} = {snap[key]!r}，與目前設定 "
                                     f"{cfg.get('llm', key)!r} 不同")
    if len(set(vers.values())) != 1:
        raise ValueError(f"run 的 `analyzer_ver` 不一致：{vers}")
    return next(iter(vers.values()))


def fixture_qe_runs(cfg: Any) -> dict[str, dict[str, Ranked]]:
    """fixture：以正式引擎與 fixture 擴展檔，依 `[qe]` 的 λ 在記憶體中組合並檢索（呼叫 B 的 `qe.compose`）。

    run 名稱為 `qe_runs` 把 dataset 換成 `fixture`；擴展檔為 `fixtures/expansions/{method}__fixture.jsonl`。
    """
    from qe_ir.expansion import qe as qe_mod

    fx = cfg.path("paths", "fixtures_dir")
    engine = api.open_engine("index", corpus_path=fx / "processed" / "corpus.jsonl", cfg=cfg)
    depth = int(cfg.get("output", "depth"))
    out: dict[str, dict[str, Ranked]] = {}
    for name in qe_runs(cfg):
        method = qe_method(name)
        records = qe_mod.load_expansions_jsonl(fx / "expansions" / f"{method}__fixture.jsonl",
                                               expected_analyzer_ver=engine.analyzer_ver)
        lam = qe_lambda(cfg, method)
        res = {}
        for rec in records:
            q = qe_mod.compose(rec.get("orig", {}), rec.get("expansion", {}), lam)
            res[str(rec["qid"])] = engine.search(q, "bm25", k=depth) if q else []
        out["fixture__" + name.split("__", 1)[1]] = res
    return out


def _cells_tested(r: Mapping[str, Any]) -> list[str]:
    if r["delta"] is None:
        return [f"{r['value']:.4f}", "—", "—"]
    star = "*" if r["is_sig"] else ""
    return [f"{r['value']:.4f}", f"{r['delta']:+.4f}{star}", f"{r['adj_p']:.3g}"]


def format_results(rows: Sequence[Mapping[str, Any]], *, baseline: str, settings: Mapping[str, Any],
                   n_queries: int, lambdas: Mapping[str, float], notes: Sequence[str] = (),
                   provisional: bool = False) -> str:
    """T08-03 總表的 Markdown：單一表格（baseline、排序模型、QE 三段）＋ condensed-list 對照列。

    不寫 git hash 與時間戳：T08-02 重現時要能與版控中的 `docs/reports/results.md` 逐位元組比對。
    """
    map_metric = f"map@{int(settings['map_depth'])}"
    by_run: dict[str, dict[str, Mapping[str, Any]]] = {}
    family: dict[str, str] = {}
    for r in rows:
        by_run.setdefault(r["run_name"], {})[r["metric"]] = r
        family[r["run_name"]] = r["family"]

    def label(name: str) -> str:
        if name == baseline:
            return "bm25（baseline）"
        if family[name] == "qe":
            m = qe_method(name)
            return f"{m}（λ = {lambdas[m]:g}）"
        return name.split("__")[1]

    head = ["方法", "run", "nDCG@10", "Δ", "adj p", "Recall@100", "Δ", "adj p",
            "MAP", "Δ", "adj p", "judged@10", "Δ judged@10"]
    sections = {"model": "**排序模型**", "qe": "**QE（bm25 + λ）**"}
    lines = []
    if provisional:
        lines += ["> **暫定**：成員 B 的 `evaluate_run()` 尚未依 `api.sort_key` 處理同分文件（D-36），"
                  "修正後以同一指令重跑。", ""]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    prev = "baseline"
    for name in by_run:
        if family[name] != prev:
            prev = family[name]
            lines.append("| " + " | ".join([sections[prev]] + [""] * (len(head) - 1)) + " |")
        m, j = by_run[name], by_run[name]["judged@10"]
        cells = [label(name), f"`{name}`", *_cells_tested(m["ndcg@10"]), *_cells_tested(m["recall@100"]),
                 *_cells_tested(m[map_metric]), f"{j['value']:.4f}",
                 "—" if j["delta"] is None else f"{j['delta']:+.4f}"]
        lines.append("| " + " | ".join(cells) + " |")

    lines += ["", "對照（condensed-list：移除未標註文件後重算，不檢定；結論以上表為準，偏差見附註）：", "",
              "| 方法 | condensed nDCG@10 | Δ |", "|---|---|---|"]
    for name in by_run:
        c = by_run[name][CONDENSED]
        lines.append(f"| {label(name)} | {c['value']:.4f} | {'—' if c['delta'] is None else format(c['delta'], '+.4f')} |")

    models = [n.split("__")[1] for n in by_run if family[n] == "model"]
    qes = [qe_method(n) for n in by_run if family[n] == "qe"]
    lam_text = "、".join(f"{m} {lambdas[m]:g}" for m in qes)
    lines += ["", f"- n = {n_queries} 個 query（沒有結果或沒有相關文件的 query 以 0 計入）；baseline `{baseline}`。",
              f"- 檢定：{settings['sig_test']}（配對）、α = {settings['alpha']}、多重比較校正 {settings['mtc_method']}；"
              f"nDCG@10、Recall@100、MAP 每個指標分兩個 family：排序模型（{'、'.join(models)}）與 QE（{'、'.join(qes)}），"
              f"各自校正（m = {len(models)}、{len(qes)}）；共 {3 * (len(models) + len(qes))} 個檢定，未做全域校正。"
              "`*` 表示 adj p < α。judged@10 只描述、不檢定（D-35、D-41）。",
              "- 排序模型的列與 `rank_models.md`（T04-01）相同。",
              f"- QE 皆以 bm25 計分，λ 為 `[qe]` 的主表值（D-19～D-21）：{lam_text}。",
              f"- 分級 nDCG@10；Recall@100、MAP 以 grade ≥ {settings['binary_threshold']} 為相關；MAP 為 {map_metric}。",
              "- 未標註文件視為不相關（CONTRACTS §9-4）；各方法的 judged@10 不同，見上表。",
              "- condensed-list 移除未標註文件後重算，本身會偏向未標註文件較多的系統；它與標準評估的差異"
              "不能單獨歸因於標註池，只作對照。",
              *[f"- {n}" for n in notes],
              "- 由 `uv run python src/main.py rank-report results` 產生，勿手改。"]
    return "\n".join(lines) + "\n"


# ---------- T04-05 欄位消融 ----------

ABLATION_MODELS = ("bm25f_a", "bm25f_b")


def full_run_name(dataset: str, model: str, weights: Mapping[str, float]) -> str:
    return f"{dataset}__{model}__none__{runs_mod.default_variant(model, weights)}"


def ablation_experiments(cfg: Any, dataset: str | None = None) -> list[dict[str, Any]]:
    """消融清單（`[[experiments]]` 項目的形式）：每個 bm25f model × 每個欄位權重設為 0，其餘不變。"""
    dataset = dataset or str(cfg.get("data", "dataset"))
    weights = cfg.get("rank", "field_weights")
    out = []
    for model in ABLATION_MODELS:
        for field in api.FIELDS:
            name = full_run_name(dataset, model, {**weights, field: 0})
            out.append({"run_name": name, "model": model, "qe": "none", "field_weights": {field: 0}})
    return out


def removed_field(exp: Mapping[str, Any]) -> str:
    (field,) = [f for f, w in exp["field_weights"].items() if w == 0]
    return field


def ablation_table(
    results_by_model: Mapping[str, Mapping[str, Mapping[str, Ranked]]],
    full_runs: Mapping[str, str],
    qrels: Mapping[str, Mapping[str, int]],
    settings: Mapping[str, Any],
    seed: int,
) -> list[dict[str, Any]]:
    """每個 model 以完整版為 baseline 呼叫 `model_table()`；回傳格式同 `rank_models.csv` 的列。"""
    rows: list[dict[str, Any]] = []
    for model in ABLATION_MODELS:
        if model in results_by_model:
            rows += model_table(results_by_model[model], qrels, full_runs[model], settings, seed)
    return rows


def format_ablation(rows: Sequence[Mapping[str, Any]], *, exps: Sequence[Mapping[str, Any]],
                    full_runs: Mapping[str, str], settings: Mapping[str, Any], n_queries: int,
                    base_weights: Mapping[str, float], notes: Sequence[str] = (), provisional: bool = False) -> str:
    """消融表 Markdown：每個 model 一張表（完整版 + 移除各欄位），並列出 nDCG@10 下降最多的欄位。"""
    map_metric = f"map@{int(settings['map_depth'])}"
    removed = {e["run_name"]: removed_field(e) for e in exps}
    by_run: dict[str, dict[str, Mapping[str, Any]]] = {}
    for r in rows:
        by_run.setdefault(r["run_name"], {})[r["metric"]] = r

    def tested(r: Mapping[str, Any]) -> list[str]:
        if r["delta"] is None:
            return [f"{r['value']:.4f}", "—", "—"]
        return [f"{r['value']:.4f}", f"{r['delta']:+.4f}{'*' if r['is_sig'] else ''}", f"{r['adj_p']:.3g}"]

    lines = ["# 欄位消融（敏感度分析）", "",
             "> 敏感度分析：不改變主表（CONTRACTS §6 固定值）。每列把一個欄位的權重設為 0，其餘權重不變。", ""]
    if provisional:
        lines += ["> **暫定**：成員 B 的 `evaluate_run()` 尚未依 `api.sort_key` 處理同分文件（D-36），"
                  "修正後以同一指令重跑。", ""]
    head = ["移除欄位", "run", "nDCG@10", "Δ", "adj p", "Recall@100", "Δ", "adj p", "MAP", "Δ", "adj p",
            "judged@10", "Δ judged@10"]
    summary = []
    for model in ABLATION_MODELS:
        full = full_runs.get(model)
        if full not in by_run:
            continue
        lines += [f"## {model}", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        names = [full] + [e["run_name"] for e in exps if e["model"] == model and e["run_name"] in by_run]
        for name in names:
            m = by_run[name]
            j = m["judged@10"]
            label = "（完整，baseline）" if name == full else removed[name]
            cells = [label, f"`{name}`", *tested(m["ndcg@10"]), *tested(m["recall@100"]), *tested(m[map_metric]),
                     f"{j['value']:.4f}", "—" if j["delta"] is None else f"{j['delta']:+.4f}"]
            lines.append("| " + " | ".join(cells) + " |")
        drops = [(by_run[n]["ndcg@10"]["delta"], removed[n]) for n in names[1:]]
        if drops and min(drops)[0] < 0:
            delta, field = min(drops)
            summary.append(f"- {model}：移除 `{field}` 時 nDCG@10 下降最多（{delta:+.4f}）。")
        elif drops:
            summary.append(f"- {model}：移除任一欄位都沒有使 nDCG@10 下降。")
        lines.append("")
    lines += ["## 摘要", "", *summary, "",
              f"- n = {n_queries} 個 query；baseline 為同一 model 的完整版（欄位權重 "
              + "、".join(f"{f} {w:g}" for f, w in base_weights.items()) + "，CONTRACTS §6）。",
              f"- 檢定：{settings['sig_test']}（配對）、α = {settings['alpha']}、多重比較校正 {settings['mtc_method']}，"
              "每個 model × 每個指標一個 family（m = 5）；`*` 表示 adj p < α。judged@10 只描述、不檢定。",
              "- idf 一律取自 contents（D-13），contents 仍包含被移除的欄位；消融只改變 tf 的加權。",
              *[f"- {n}" for n in notes],
              "- 由 `uv run python src/main.py rank-report ablation` 產生，勿手改。"]
    return "\n".join(lines) + "\n"


def fixture_ablation(cfg: Any) -> tuple[dict[str, dict[str, dict[str, Ranked]]], dict[str, str],
                                         list[dict[str, Any]], dict[str, dict[str, int]]]:
    """fixture：以正式引擎在記憶體中產生完整版與消融的結果（不寫檔）。"""
    from qe_ir.data.wands import read_queries

    fx = cfg.path("paths", "fixtures_dir") / "processed"
    queries = read_queries(fx / "queries.tsv")
    cache = runs_mod.EngineCache(fx / "corpus.jsonl")
    weights = cfg.get("rank", "field_weights")
    exps = ablation_experiments(cfg, dataset="fixture")
    full = {m: full_run_name("fixture", m, weights) for m in ABLATION_MODELS}
    results: dict[str, dict[str, dict[str, Ranked]]] = {m: {} for m in ABLATION_MODELS}
    engine, *_ = cache.get(cfg)
    for m in ABLATION_MODELS:
        results[m][full[m]] = runs_mod.search_queries(cfg, engine, m, queries)[0]
    for e in exps:
        ecfg = runs_mod.experiment_config(cfg, e)
        engine, *_ = cache.get(ecfg)
        results[e["model"]][e["run_name"]] = runs_mod.search_queries(ecfg, engine, e["model"], queries)[0]
    return results, full, exps, ev.load_qrels_dict(fx / "qrels.tsv")


# ---------- T04-08 k1 敏感度 ----------

SWEEP_FIELDS = ("k1", "run_name")


def k1_sweep_settings(cfg: Any) -> tuple[str, str, list[float]]:
    """`[rank_report]` 的 (掃描 model, 對照 model, 由小到大的 k1 清單)；不合規 → ValueError。"""
    model = str(cfg.get("rank_report", "k1_sweep_model"))
    ref = str(cfg.get("rank_report", "k1_sweep_reference"))
    k1s = [float(k) for k in cfg.get("rank_report", "k1_sweep")]
    if model not in api.MODELS or model == "vsm":
        raise ValueError(f"k1_sweep_model 必須是使用 k1 的模型（bm25、bm25f_a、bm25f_b），目前為 {model!r}")
    if ref not in api.MODELS or ref == model:
        raise ValueError(f"k1_sweep_reference 必須是 {api.MODELS} 之一且不同於 k1_sweep_model，目前為 {ref!r}")
    if not k1s or any(k <= 0 for k in k1s) or len(set(k1s)) != len(k1s):
        raise ValueError(f"k1_sweep 必須是不重複的正數清單，目前為 {k1s}")
    return model, ref, sorted(k1s)


def k1_sweep_experiments(cfg: Any, dataset: str) -> list[dict[str, Any]]:
    """掃描清單（`[[experiments]]` 項目的形式，交給 `runs.run_grid(experiments=...)`）；不寫入 config。

    run 名稱 = 主表名稱 + `-k{k1}`（例 `wands__bm25f_a__none__w32211-k2.5`）。
    """
    model, _, k1s = k1_sweep_settings(cfg)
    base = f"{dataset}__{model}__none__{runs_mod.default_variant(model, cfg.get('rank', 'field_weights'))}"
    return [{"run_name": f"{base}-k{k:g}", "model": model, "qe": "none", "k1": k} for k in k1s]


def k1_sweep_table(sweep: Mapping[float, Mapping[str, Ranked]], refs: Mapping[str, Mapping[str, Ranked]],
                   qrels: Mapping[str, Mapping[str, int]], settings: Mapping[str, Any]
                   ) -> tuple[dict[float, dict[str, float]], dict[str, dict[str, float]],
                              dict[float, dict[str, dict[str, float]]], dict[str, dict[str, dict[str, float]]]]:
    """以 B 的 `evaluate_run()`／`evaluate_condensed()` 計算 (各 k1 平均, 各對照 model 平均, 各 k1 逐 query, 對照逐 query)。

    `refs` 為 model → 固定參數（主表）結果。
    """
    kw = {"binary_threshold": int(settings["binary_threshold"]), "map_depth": int(settings["map_depth"])}

    def one(res: Mapping[str, Ranked]) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
        m, pq = ev.evaluate_run(res, qrels, **kw)
        cm, _ = ev.evaluate_condensed(res, qrels, **kw)
        return {**m, CONDENSED: cm["ndcg@10"]}, pq

    means, per_q, ref_means, ref_pq = {}, {}, {}, {}
    for k, res in sweep.items():
        means[k], per_q[k] = one(res)
    for model, res in refs.items():
        ref_means[model], ref_pq[model] = one(res)
    return means, ref_means, per_q, ref_pq


def best_k1_tests(means: Mapping[float, Mapping[str, float]], per_q: Mapping[float, Mapping[str, Mapping[str, float]]],
                  ref_mean: Mapping[str, float], ref_pq: Mapping[str, Mapping[str, float]],
                  settings: Mapping[str, Any], seed: int) -> list[dict[str, Any]]:
    """三個檢定指標各自的最佳 k1（同分取較小的 k1）與對照 model 的配對檢定（**單一比較，不校正**）。"""
    out = []
    for short in TESTED_METRICS:
        metric = f"map@{int(settings['map_depth'])}" if short == "map" else short
        k = max(sorted(means), key=lambda x: (means[x][metric], -x))
        (t,) = ev.significance_test(ref_pq[metric], {"best": per_q[k][metric]}, method=str(settings["sig_test"]),
                                    mtc_method=str(settings["mtc_method"]), alpha=float(settings["alpha"]), seed=seed)
        out.append({"metric": metric, "k1": k, "value": means[k][metric], "ref": ref_mean[metric],
                    "delta": means[k][metric] - ref_mean[metric], "raw_p": t["raw_p"]})
    return out


def write_k1_sweep_csv(path: Path, means: Mapping[float, Mapping[str, float]], names: Mapping[float, str],
                       metrics: Sequence[str]) -> Path:
    """`k1,run_name,{指標…}`；數值 6 位小數。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([*SWEEP_FIELDS, *metrics])
        for k in sorted(means):
            w.writerow([f"{k:g}", names[k], *(f"{means[k][m]:.6f}" for m in metrics)])
    return path


def format_k1_sweep(means: Mapping[float, Mapping[str, float]], ref_means: Mapping[str, Mapping[str, float]],
                    tests: Sequence[Mapping[str, Any]], *, model: str, ref: str, ref_names: Mapping[str, str],
                    fixed_k1: float, fixed_b: float, settings: Mapping[str, Any], n_queries: int, anchor_ok: bool | None,
                    notes: Sequence[str] = ()) -> str:
    """T04-08 報告 Markdown：掃描表（含與對照 model 的差）、固定參數對照、最佳 k1 比較與解讀限制。"""
    mm = f"map@{int(settings['map_depth'])}"
    cols = [("nDCG@10", "ndcg@10"), ("Recall@100", "recall@100"), ("MAP", mm), ("judged@10", "judged@10")]
    best = {m: max(sorted(means), key=lambda x: (means[x][m], -x)) for _, m in cols}
    r = ref_means[ref]
    head = ["k1"] + [h for label, _ in cols for h in (label, f"Δ vs {ref}")] + ["condensed nDCG@10"]
    lines = [f"# {model} 的 k1 敏感度分析（T04-08）", "",
             f"> **敏感度分析，不改變主表**（CONTRACTS §6 固定 k1 = {fixed_k1:g}、b = {fixed_b:g}）。只改 {model} 的 k1；"
             f"b 與欄位權重固定。Δ 為與固定參數 {ref}（主表 run）的差；粗體為各指標最佳值。", "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for k in sorted(means):
        cells = [f"{k:g}" + ("（主表）" if k == fixed_k1 else "")]
        for _, m in cols:
            v = f"{means[k][m]:.4f}"
            cells += [f"**{v}**" if best[m] == k else v, f"{means[k][m] - r[m]:+.4f}"]
        cells.append(f"{means[k][CONDENSED]:.4f}")
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "固定參數（主表 run）對照：", "",
              "| model | run | nDCG@10 | Recall@100 | MAP | judged@10 | condensed nDCG@10 |", "|---|---|---|---|---|---|---|"]
    for m in sort_runs(ref_names.values()):
        model_m = m.split("__")[1]
        v = ref_means[model_m]
        lines.append(f"| {model_m} | `{m}` | " + " | ".join(f"{v[x]:.4f}" for _, x in cols) + f" | {v[CONDENSED]:.4f} |")
    lines += ["", f"## 最佳 k1 的 {model} 與固定參數 {ref} 比較", "",
              f"| 指標 | 最佳 k1 | {model} | {ref} | Δ | raw p |", "|---|---|---|---|---|---|"]
    label = {m: lab for lab, m in cols}
    for t in tests:
        lines.append(f"| {label[t['metric']]} | {t['k1']:g} | {t['value']:.4f} | {t['ref']:.4f} | "
                     f"{t['delta']:+.4f} | {t['raw_p']:.3g} |")
    lines += ["", f"{model} 首次不低於 {ref} 的 k1："]
    for lab, m in cols:
        ks = [k for k in sorted(means) if means[k][m] >= r[m]]
        lines.append(f"- {lab}：" + (f"k1 = {ks[0]:g}" if ks else "掃描範圍內未追上"))
    lines += ["", "## 解讀限制", "",
              f"1. **最佳 k1 是用全部 {n_queries} 個測試 query 的 qrels 選出**（沒有保留的驗證集），"
              "「最佳 k1」的結果偏樂觀，只能當作敏感度證據，不能當作調好參數的模型與主表比較。",
              f"2. **p 值為單一比較、未做多重比較校正**：每個指標只比較最佳 k1 與 {ref} 一次"
              f"（{settings['sig_test']}，配對），且最佳 k1 本身就是依同一份 qrels 選出。", "",
              "## 附註", "",
              f"- n = {n_queries} 個 query（沒有結果或沒有相關文件的 query 以 0 計入）。指標與檢定一律呼叫成員 B 的 `evaluate.py`。",
              f"- 分級 nDCG@10；Recall@100、MAP 以 grade ≥ {settings['binary_threshold']} 為相關；MAP 為 {mm}。",
              *([f"- 錨點：k1 = {fixed_k1:g} 的掃描 run 與主表 `{ref_names[model]}` 指標"
                 + ("一致。" if anchor_ok else "**不一致**，請檢查。")] if anchor_ok is not None else []),
              *[f"- {n}" for n in notes],
              "- 由 `uv run python src/main.py rank-report k1-sweep` 產生，勿手改。"]
    return "\n".join(lines) + "\n"


# ---------- T04-04 效率 ----------

def machine_info() -> dict[str, Any]:
    """D-06：CPU 型號、邏輯核心數、RAM、Python、作業系統、numpy 版本。"""
    import os
    import platform

    import numpy as np

    from qe_ir.core.env import total_ram_gb

    cpu = platform.processor() or platform.machine()
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    ram = total_ram_gb()
    return {"cpu": cpu, "cpu_logical_cores": os.cpu_count(), "ram_total_gib": None if ram is None else round(ram, 1),
            "python": platform.python_version(), "os": platform.platform(), "numpy": np.__version__}


def _pct(values: Sequence[float], q: float) -> float:
    import numpy as np

    return float(np.percentile(np.asarray(values), q))


def measure_efficiency(cfg: Any, corpus: Path, queries_path: Path, repeats: int = 3,
                       models: Sequence[str] = api.MODELS) -> list[tuple[str, float, str]]:
    """回傳 efficiency.csv 的列 `(item, value, unit)`。

    建索引：`build_from_corpus`（記憶體內）→ 存到暫存目錄（大小 = 引擎自己的檔案，不含 Pyserini）→ 重新載入。
    延遲：每個 model 先暖機（impact 計算 + 一輪不計時），再計時 `repeats` 輪，p50／p95 取自全部逐 query 時間。
    """
    import resource
    import tempfile
    import time

    from qe_ir.data.wands import read_queries
    from qe_ir.engine.index import Index, _dir_size, build_from_corpus
    from qe_ir.engine.rank import RankEngine

    if repeats < 1:
        raise ValueError("repeats 必須 ≥ 1")
    queries = read_queries(queries_path)
    rows: list[tuple[str, float, str]] = []
    t0 = time.perf_counter()
    index = build_from_corpus(corpus, cfg)
    t_build = time.perf_counter() - t0
    peak_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux：KiB
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "index"
        t1 = time.perf_counter()
        index.save(out)
        t_save = time.perf_counter() - t1
        size = _dir_size(out)
        t2 = time.perf_counter()
        loaded = Index.load(out, expect_analyzer_ver=index.analyzer_ver)
        t_load = time.perf_counter() - t2
    rows += [("num_docs", index.num_docs, "count"), ("vocab_size", len(index.vocab), "count"),
             ("index_size", size / 2**20, "MiB"), ("index_build_time", t_build, "s"),
             ("index_save_time", t_save, "s"), ("index_load_time", t_load, "s"),
             ("build_peak_rss", peak_mib, "MiB")]
    engine = RankEngine(loaded, cfg.get("rank", "k1"), cfg.get("rank", "b"), cfg.get("rank", "field_weights"))
    rows += [("queries", len(queries), "count"), ("latency_repeats", repeats, "count")]
    for model in models:
        t3 = time.perf_counter()
        engine.search({"__warmup__": 1.0}, model, k=1)
        runs_mod.search_queries(cfg, engine, model, queries)  # 暖機一輪，不計時
        warm = time.perf_counter() - t3
        lat: list[float] = []
        for _ in range(repeats):
            lat += runs_mod.search_queries(cfg, engine, model, queries)[1]
        ms = [x * 1000 for x in lat]
        rows += [(f"query_latency_p50_{model}", _pct(ms, 50), "ms"), (f"query_latency_p95_{model}", _pct(ms, 95), "ms"),
                 (f"query_latency_mean_{model}", sum(ms) / len(ms), "ms"), (f"warmup_time_{model}", warm, "s")]
    info = machine_info()
    rows += [("cpu_logical_cores", float(info["cpu_logical_cores"] or 0), "count")]
    if info["ram_total_gib"] is not None:
        rows.append(("ram_total", info["ram_total_gib"], "GiB"))
    return [(item, float(value), unit) for item, value, unit in rows]


def write_efficiency_csv(path: Path, rows: Sequence[tuple[str, float, str]]) -> Path:
    """`item,value,unit`（CONTRACTS §2）；數值 6 位有效數字。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["item", "value", "unit"])
        for item, value, unit in rows:
            w.writerow([item, f"{value:.6g}", unit])
    return path


def format_efficiency(rows: Sequence[tuple[str, float, str]], info: Mapping[str, Any], *, dataset: str) -> str:
    """報告用 Markdown：機器規格、索引、各 model 延遲。"""
    v = {item: (value, unit) for item, value, unit in rows}
    models = [m for m in api.MODELS if f"query_latency_p50_{m}" in v]
    lines = [f"# 效率（{dataset}）", "",
             "> 只在同一台機器上比較（D-06）。由 `uv run python src/main.py rank-report efficiency` 產生，勿手改。", "",
             "## 機器", "",
             f"- CPU：{info['cpu']}（{info['cpu_logical_cores']} 個邏輯核心）；僅 CPU",
             f"- RAM：{info['ram_total_gib']} GiB",
             f"- Python {info['python']}、numpy {info['numpy']}；{info['os']}", "",
             "## 索引", "", "| 項目 | 值 |", "|---|---|",
             f"| 文件數 | {v['num_docs'][0]:.0f} |", f"| 詞彙數 | {v['vocab_size'][0]:.0f} |",
             f"| 索引大小（分欄位 + 串接 + forward，不含 Pyserini） | {v['index_size'][0]:.3f} MiB |",
             f"| 建索引時間（記憶體內，含 `analyze()`） | {v['index_build_time'][0]:.2f} s |",
             f"| 存檔 / 載入時間 | {v['index_save_time'][0]:.2f} s / {v['index_load_time'][0]:.2f} s |",
             f"| 建索引後 RSS 峰值 | {v['build_peak_rss'][0]:.0f} MiB |", "",
             f"## Query 延遲（{v['queries'][0]:.0f} 個 query × {v['latency_repeats'][0]:.0f} 輪，暖機後；含斷詞，top-1000）", "",
             "| model | p50 (ms) | p95 (ms) | mean (ms) | 暖機 (s) |", "|---|---|---|---|---|"]
    for m in models:
        lines.append(f"| {m} | {v[f'query_latency_p50_{m}'][0]:.3f} | {v[f'query_latency_p95_{m}'][0]:.3f} | "
                     f"{v[f'query_latency_mean_{m}'][0]:.3f} | {v[f'warmup_time_{m}'][0]:.2f} |")
    lines += ["", "- 暖機含第一次查詢時預先計算各 model 的 impact 陣列，以及一輪不計時的查詢。",
              "- 單次量測；時間會受機器負載影響。"]
    return "\n".join(lines) + "\n"


# ---------- 子命令 ----------

def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("models", help="T04-01：排序模型比較主表 + 顯著性 + judged@10")
    p.add_argument("--fixture", action="store_true", help="在 fixture 上以正式引擎即時產生四個 model 的結果")
    p.add_argument("--runs", nargs="+", type=Path, default=None,
                   help="run 檔路徑（預設：[rank_report] model_runs）")
    p.add_argument("--baseline", default=None, help="baseline run 名稱（預設 {dataset}__bm25__none__base）")
    p.add_argument("--out-dir", type=Path, default=None,
                   help="輸出目錄（預設 [eval] eval_dir/tables，並更新 [paths] models_report；指定時只寫這裡）")
    p = sub.add_parser("ablation", help="T04-05：欄位消融表（敏感度分析）")
    p.add_argument("--fixture", action="store_true", help="在 fixture 上以正式引擎即時產生（不需 run 檔）")
    p.add_argument("--out-dir", type=Path, default=None,
                   help="輸出目錄（預設 [eval] eval_dir/tables，並更新 [paths] ablation_report；指定時只寫這裡）")
    p = sub.add_parser("efficiency", help="T04-04：索引大小、建索引時間、query 延遲 p50/p95")
    p.add_argument("--fixture", action="store_true", help="在 fixture 上量測（須搭配 --out-dir，不覆寫正式結果）")
    p.add_argument("--repeats", type=int, default=3, help="計時輪數（預設 3）")
    p.add_argument("--out-dir", type=Path, default=None,
                   help="輸出目錄（預設 [eval] eval_dir：efficiency.csv，tables/efficiency.md，"
                        "並更新 [paths] efficiency_report；指定時只寫這裡）")
    p = sub.add_parser("k1-sweep", help="T04-08：k1 一維敏感度（[rank_report] k1_sweep；不改主表）")
    p.add_argument("--fixture", action="store_true", help="在 fixture 上執行（須搭配 --out-dir，不覆寫正式結果）")
    p.add_argument("--force", action="store_true", help="掃描 run 一律重跑（預設：已存在且參數一致則跳過）")
    p.add_argument("--out-dir", type=Path, default=None,
                   help="輸出目錄（預設 [rank_report] sensitivity_dir/k1_{model}：runs/、k1_sweep.csv、k1_sweep.md）")
    p = sub.add_parser("results", help="T08-03：結果總表（4 個排序模型 + 3 個 QE run + 顯著性）")
    p.add_argument("--fixture", action="store_true",
                   help="在 fixture 上以正式引擎即時產生（須搭配 --out-dir，不覆寫正式結果）")
    p.add_argument("--out-dir", type=Path, default=None,
                   help="輸出目錄（預設 [eval] eval_dir/tables，並更新 [paths] results_report；指定時只寫這裡）")
    p = sub.add_parser("registry", help="T04-02：實驗登錄表（run meta + metrics.csv）")
    p.add_argument("--fixture", action="store_true", help="讀 fixture 的 run（須搭配 --out，不覆寫正式登錄表）")
    p.add_argument("--runs-dir", type=Path, default=None, help="run 目錄（預設 [paths] runs_dir）")
    p.add_argument("--metrics", type=Path, default=None, help="B 的 metrics.csv（預設 [eval] eval_dir/metrics.csv）")
    p.add_argument("--out", type=Path, default=None, help="輸出檔（預設 [paths] experiments_report）")
    p = sub.add_parser("summary", help="排序實驗摘要（讀 models／ablation／k1-sweep／efficiency 已產生的結果，不重算）")
    p.add_argument("--out", type=Path, default=None, help="輸出檔（預設 [paths] ranking_summary_report）")


def run(args) -> int:
    from qe_ir.core.config import load_config

    cfg = load_config()
    if args.action == "registry":
        return _run_registry(cfg, args)
    if args.action == "ablation":
        return _run_ablation(cfg, args)
    if args.action == "efficiency":
        return _run_efficiency(cfg, args)
    if args.action == "k1-sweep":
        return _run_k1_sweep(cfg, args)
    if args.action == "results":
        return _run_results(cfg, args)
    if args.action == "summary":
        from qe_ir.experiments.rank_summary import run_summary

        return run_summary(cfg, args)
    return _run_models(cfg, args)


def _run_ablation(cfg: Any, args) -> int:
    settings = ev.eval_settings(cfg)
    seed, depth = int(cfg.get("output", "seed")), int(cfg.get("output", "depth"))
    try:
        if args.fixture:
            results, full, exps, qrels = fixture_ablation(cfg)
            notes = [f"fixture，`analyzer_ver` {api.analyzer_ver()}"]
        else:
            dataset = str(cfg.get("data", "dataset"))
            weights = cfg.get("rank", "field_weights")
            exps = ablation_experiments(cfg)
            full = {m: full_run_name(dataset, m, weights) for m in ABLATION_MODELS}
            runs_dir = cfg.path("paths", "runs_dir")
            results, notes = {}, []
            for m in ABLATION_MODELS:
                names = [full[m]] + [e["run_name"] for e in exps if e["model"] == m]
                try:
                    results[m], n = load_runs([runs_mod.run_path(runs_dir, x) for x in names], depth,
                                              with_git=False)
                except FileNotFoundError as exc:
                    raise FileNotFoundError(f"{exc}；消融 run 請以 `run --grid` 產生") from exc
                notes += n
            qrels = ev.load_qrels_dict(cfg.path("data", "processed_dir") / "qrels.tsv")
        rows = ablation_table(results, full, qrels, settings, seed)
    except (FileNotFoundError, ValueError) as exc:
        print(f"rank-report ablation：{exc}", file=sys.stderr)
        return 2
    out_dir = args.out_dir or Path(settings["eval_dir"]) / "tables"
    csv_path = write_table_csv(out_dir / "rank_ablation.csv", rows)
    md = format_ablation(rows, exps=exps, full_runs=full, settings=settings, n_queries=len(qrels),
                         base_weights={f: cfg.get("rank", "field_weights")[f] for f in api.FIELDS}, notes=notes, provisional=not b_ties_follow_contract())
    md_paths = _write_reports(md, _report_paths(cfg, args, out_dir / "rank_ablation.md", "ablation_report"))
    print(md)
    print(f"已寫出 {csv_path}、" + "、".join(str(p) for p in md_paths))
    return 0


def _write_reports(md: str, paths: Sequence[Path]) -> list[Path]:
    """同一份 Markdown 寫到每個路徑（必要時建立目錄）。"""
    for p in paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")
    return list(paths)


def _report_paths(cfg: Any, args, default: Path, key: str) -> list[Path]:
    """`default` 之外，未指定 `--out-dir` 且非 `--fixture` 時加上 `[paths] key`（docs/reports，版控）。"""
    extra = [cfg.path("paths", key)] if args.out_dir is None and not args.fixture else []
    return [default, *extra]


def _rel(cfg: Any, p: Path) -> str:
    p = Path(p).resolve()
    return p.relative_to(cfg.root).as_posix() if p.is_relative_to(cfg.root) else p.as_posix()


def _run_k1_sweep(cfg: Any, args) -> int:
    """T04-08：以網格執行器（`runs.run_grid(experiments=...)`）產生掃描 run，再以 B 的工具評估。

    掃描 run 放 `[rank_report] sensitivity_dir`，不放 runs_dir、不進 `[[experiments]]`：主表與 B 的 `eval` 都不會掃到。
    """
    if args.fixture and args.out_dir is None:
        print("rank-report k1-sweep --fixture 必須以 --out-dir 指定輸出目錄（不覆寫正式結果）", file=sys.stderr)
        return 2
    settings = ev.eval_settings(cfg)
    seed, depth = int(cfg.get("output", "seed")), int(cfg.get("output", "depth"))
    try:
        model, ref, _ = k1_sweep_settings(cfg)
        if args.fixture:
            fx = cfg.path("paths", "fixtures_dir") / "processed"
            dataset, queries, corpus, out = "fixture", fx / "queries.tsv", fx / "corpus.jsonl", Path(args.out_dir)
            all_refs, qrels, notes = fixture_runs(cfg)
            ref_names = {n.split("__")[1]: n for n in all_refs}
            refs = {m: all_refs[ref_names[m]] for m in (model, ref)}
        else:
            dataset, corpus = str(cfg.get("data", "dataset")), None
            queries = cfg.path("data", "processed_dir") / "queries.tsv"
            out = Path(args.out_dir) if args.out_dir else cfg.path("rank_report", "sensitivity_dir") / f"k1_{model}"
            ref_names = {n.split("__")[1]: n for n in model_runs(cfg)}
            loaded, notes = load_runs([runs_mod.run_path(cfg.path("paths", "runs_dir"), ref_names[m])
                                       for m in (model, ref)], depth)
            refs = {m: loaded[ref_names[m]] for m in (model, ref)}
            qrels = ev.load_qrels_dict(cfg.path("data", "processed_dir") / "qrels.tsv")
        ref_names = {m: ref_names[m] for m in (model, ref)}
        exps = k1_sweep_experiments(cfg, dataset)
        runs_dir = out / "runs"
        runs_mod.run_grid(cfg, out_dir=runs_dir, queries_path=queries, corpus=corpus, force=args.force,
                          experiments=exps)
        paths = {e["k1"]: runs_mod.run_path(runs_dir, e["run_name"]) for e in exps}
        sweep = {k: runs_mod.read_run(p, depth=depth) for k, p in paths.items()}
        means, ref_means, per_q, ref_pq = k1_sweep_table(sweep, refs, qrels, settings)
        tests = best_k1_tests(means, per_q, ref_means[ref], ref_pq[ref], settings, seed)
    except (FileNotFoundError, ValueError) as exc:
        print(f"rank-report k1-sweep：{exc}", file=sys.stderr)
        return 2
    metrics = metric_names(int(settings["map_depth"]))
    fixed_k1 = float(cfg.get("rank", "k1"))
    anchor_ok = (all(abs(means[fixed_k1][m] - ref_means[model][m]) < 1e-12 for m in metrics)
                 if fixed_k1 in means else None)
    meta = runs_mod.read_meta(next(iter(paths.values())))
    git = meta.get("git", {})
    notes = [*notes, f"掃描 run：`{_rel(cfg, runs_dir)}/`（{len(paths)} 個），git {str(git.get('commit', '?'))[:7]}"
             f"{'+dirty' if git.get('dirty') else ''}、`analyzer_ver` {meta.get('analyzer_ver')}；"
             f"數值見 `{_rel(cfg, out / 'k1_sweep.csv')}`"]
    csv_path = write_k1_sweep_csv(out / "k1_sweep.csv", means, {e["k1"]: e["run_name"] for e in exps}, metrics)
    md = format_k1_sweep(means, ref_means, tests, model=model, ref=ref, ref_names=ref_names, fixed_k1=fixed_k1,
                         fixed_b=float(cfg.get("rank", "b")), settings=settings, n_queries=len(qrels),
                         anchor_ok=anchor_ok, notes=notes)
    written = [csv_path, out / "k1_sweep.md"]
    written[1].write_text(md, encoding="utf-8")
    if not args.fixture:
        report = cfg.path("paths", "k1_sweep_report")
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(md, encoding="utf-8")
        written.append(report)
    print(md)
    print("已寫出 " + "、".join(str(p) for p in written))
    return 0


def _run_efficiency(cfg: Any, args) -> int:
    if args.fixture and args.out_dir is None:
        print("rank-report efficiency --fixture 必須以 --out-dir 指定輸出目錄（不覆寫正式結果）", file=sys.stderr)
        return 2
    if args.fixture:
        base, dataset = cfg.path("paths", "fixtures_dir") / "processed", "fixture"
    else:
        base, dataset = cfg.path("data", "processed_dir"), str(cfg.get("data", "dataset"))
    try:
        rows = measure_efficiency(cfg, base / "corpus.jsonl", base / "queries.tsv", repeats=args.repeats)
    except (FileNotFoundError, ValueError) as exc:
        print(f"rank-report efficiency：{exc}", file=sys.stderr)
        return 2
    out_dir = args.out_dir or Path(ev.eval_settings(cfg)["eval_dir"])
    csv_path = write_efficiency_csv(out_dir / "efficiency.csv", rows)
    md = format_efficiency(rows, machine_info(), dataset=dataset)
    md_paths = _write_reports(md, _report_paths(cfg, args, out_dir / "tables" / "efficiency.md", "efficiency_report"))
    print(md)
    print(f"已寫出 {csv_path}、" + "、".join(str(p) for p in md_paths))
    return 0


def _run_registry(cfg: Any, args) -> int:
    if args.fixture and args.out is None:
        print("rank-report registry --fixture 必須以 --out 指定輸出檔（不覆寫正式登錄表）", file=sys.stderr)
        return 2
    runs_dir = args.runs_dir or (cfg.path("paths", "fixtures_dir") / "runs" if args.fixture
                                 else cfg.path("paths", "runs_dir"))
    metrics = args.metrics or Path(ev.eval_settings(cfg)["eval_dir"]) / "metrics.csv"
    out = args.out or cfg.path("paths", "experiments_report")
    current = api.analyzer_ver()
    rows = runs_mod.registry_rows(runs_dir, metrics, current)
    try:
        source = metrics.resolve().relative_to(cfg.root).as_posix()
    except ValueError:
        source = metrics.as_posix()
    if not metrics.is_file():
        source += "（不存在）"
    md = runs_mod.format_registry(rows, current_analyzer_ver=current, metrics_source=source)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"已寫出 {out}")
    return 0


def _run_models(cfg: Any, args) -> int:
    settings = ev.eval_settings(cfg)
    seed = int(cfg.get("output", "seed"))
    depth = int(cfg.get("output", "depth"))
    try:
        if args.fixture:
            results, qrels, notes = fixture_runs(cfg)
            baseline = args.baseline or "fixture__bm25__none__base"
        else:
            if args.runs:
                paths = list(args.runs)
            else:
                runs_dir = cfg.path("paths", "runs_dir")
                paths = [runs_mod.run_path(runs_dir, n) for n in model_runs(cfg)]
            results, notes = load_runs(paths, depth, with_git=False)
            qrels = ev.load_qrels_dict(cfg.path("data", "processed_dir") / "qrels.tsv")
            baseline = args.baseline or f"{cfg.get('data', 'dataset')}__bm25__none__base"
        rows = model_table(results, qrels, baseline, settings, seed)
    except (FileNotFoundError, ValueError) as exc:
        print(f"rank-report models：{exc}", file=sys.stderr)
        return 2

    provisional = not b_ties_follow_contract()
    out_dir = args.out_dir or Path(settings["eval_dir"]) / "tables"
    csv_path = write_table_csv(out_dir / "rank_models.csv", rows)
    md = format_markdown(rows, baseline=baseline, settings=settings, n_queries=len(qrels),
                         notes=notes, provisional=provisional)
    md_paths = _write_reports(md, _report_paths(cfg, args, out_dir / "rank_models.md", "models_report"))
    print(md)
    print(f"已寫出 {csv_path}、" + "、".join(str(p) for p in md_paths))
    return 0


def write_results(cfg: Any, out_dir: Path | None = None) -> int:
    """T08-03 總表的程式入口（供 `reproduce` 以指定的 cfg 呼叫）；回傳值同 `rank-report results`。"""
    import argparse

    return _run_results(cfg, argparse.Namespace(fixture=False, out_dir=out_dir))


def _run_results(cfg: Any, args) -> int:
    """T08-03：結果總表（D-41）。"""
    if args.fixture and args.out_dir is None:
        print("rank-report results --fixture 必須以 --out-dir 指定輸出目錄（不覆寫正式結果）", file=sys.stderr)
        return 2
    settings = ev.eval_settings(cfg)
    seed, depth = int(cfg.get("output", "seed")), int(cfg.get("output", "depth"))
    try:
        qe_names = qe_runs(cfg)
        lambdas = {qe_method(n): qe_lambda(cfg, qe_method(n)) for n in qe_names}
        if args.fixture:
            results, qrels, notes = fixture_runs(cfg)
            results.update(fixture_qe_runs(cfg))
            baseline = "fixture__bm25__none__base"
            qe_names = ["fixture__" + n.split("__", 1)[1] for n in qe_names]
        else:
            runs_dir = cfg.path("paths", "runs_dir")
            names = [*model_runs(cfg), *qe_names]
            paths = [runs_mod.run_path(runs_dir, n) for n in names]
            results, _ = load_runs(paths, depth)
            analyzer_ver = check_results_meta(cfg, paths, qe_names)
            qrels = ev.load_qrels_dict(cfg.path("data", "processed_dir") / "qrels.tsv")
            baseline = f"{cfg.get('data', 'dataset')}__bm25__none__base"
            notes = ["QE run 的 model 與 λ 已與 run meta 核對（D-41）。",
                     f"7 個 run 的 `analyzer_ver` 皆為 {analyzer_ver}；LLM 擴展：model `{cfg.get('llm', 'model')}`、"
                     f"prompt `{cfg.get('llm', 'prompt_ver')}`（只讀正式快取）。"]
        models = [r for r in sort_runs(results) if r != baseline and r not in qe_names]
        rows = model_table(results, qrels, baseline, settings, seed, families={"model": models, "qe": qe_names})
    except (FileNotFoundError, ValueError) as exc:
        print(f"rank-report results：{exc}", file=sys.stderr)
        return 2

    out_dir = Path(args.out_dir) if args.out_dir else Path(settings["eval_dir"]) / "tables"
    csv_path = write_table_csv(out_dir / "results.csv", rows, RESULTS_FIELDS)
    md = format_results(rows, baseline=baseline, settings=settings, n_queries=len(qrels), lambdas=lambdas,
                        notes=notes, provisional=not b_ties_follow_contract())
    md_paths = [out_dir / "results.md"]
    if args.out_dir is None:
        md_paths.append(cfg.path("paths", "results_report"))
    for p in md_paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")
    print(md)
    print(f"已寫出 {csv_path}、" + "、".join(str(p) for p in md_paths))
    return 0
