"""`reproduce` 子命令：從原始資料重跑到 T08-03 結果總表（T08-02；plans/T08-results.md §2）。負責人：A。

在同一個 process 中依序呼叫各模組的公開函式，並明確傳入 cfg（不開 subprocess）：

0. 前置檢查：原始檔存在且 git blob SHA-1 符合 `[data] raw_blob_sha1`；`[qe] llm_cache_dir` 不在 `llm_demo` 下，
   且 480 個 query 的正式快取都在（以 `query.csv` 計算 key，不寫檔）。`--check` 只做這一步。
1. data build＋validate（validate 有 FAIL 即停止）
2. index build：索引目錄已存在且 meta 記錄的 corpus sha256 與目前 corpus 相同 → 跳過
3. 4 個排序模型 run：`runs.run_grid(only=[rank_report] model_runs)`，沿用 `grid_status` 的跳過判斷
4. 擴展檔：B 的 Rocchio／RM3 expander；LLM 只讀正式快取（等同 `qe llm-generate --postprocess-only`）
5. 3 個 QE run：B 的 `run_qe()`，run 名稱取自 `[rank_report] qe_runs`，λ 取自 `[qe]`
6. eval：B 的 `evaluate_runs()` 等函式，行為同 `eval` 子命令的預設（掃描 runs_dir）
7. 總表：`rank-report results`（T08-03）

- 全程**不呼叫 LLM API、不需要 API key、不讀 demo 快取**（CONTRACTS §9-7）：本模組不匯入任何 LLM client，
  也不讀 `[qe]`／`[demo]` 的 demo 快取設定；快取與擴展檔路徑都經過 B 的 `ensure_not_demo_cache()`。
- config → B 函式參數的對應由本模組處理（與 `qe`／`eval` CLI 相同；以 fixture 測試核對兩者輸出一致）。
- 任何一步失敗即停止，回傳 1，並印出步驟、原因與修正方式。
- `--force`：重建索引並重跑 4 個排序模型 run（其餘步驟本來就每次重跑）。
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

HELP = "從原始資料重跑到結果總表（T08-02）：data → index → 排序 run → 擴展檔 → QE run → eval → 總表；不呼叫 LLM API"

STEPS = 7
RAW_FILES = ("query.csv", "product.csv", "label.csv")
QUERIES_FILE = "queries.tsv"


class StepError(Exception):
    """某一步失敗：步驟、原因、修正方式。"""

    def __init__(self, step: str, reason: str, fix: str = "") -> None:
        super().__init__(f"{step}：{reason}")
        self.step, self.reason, self.fix = step, reason, fix

    def report(self) -> str:
        lines = [f"reproduce 在「{self.step}」停止", f"  原因：{self.reason}"]
        if self.fix:
            lines.append(f"  修正：{self.fix}")
        return "\n".join(lines)


def git_blob_sha1(path: Path) -> str:
    """與 `git hash-object` 相同的 blob SHA-1（不需要 .git，`git archive` 匯出的目錄也能算）。"""
    h = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------- config → 參數（與 B 的 CLI 相同） ----------

def _qe_cli_defaults() -> argparse.Namespace:
    """B 的 `qe llm-generate` 選項預設值（prompt 路徑）；直接取自 B 的 parser，避免與 CLI 不一致。"""
    from qe_ir.expansion import qe

    parser = argparse.ArgumentParser()
    qe.add_arguments(parser)
    return parser.parse_args(["llm-generate"])


def llm_settings(cfg: Any) -> dict[str, Any]:
    """LLM 後處理的參數：與 `qe llm-generate --postprocess-only` 的預設相同。"""
    from qe_ir.expansion.llm import ensure_not_demo_cache, extract_prompt_ver, load_prompt_template

    prompt = Path(_qe_cli_defaults().prompt)
    prompt = prompt if prompt.is_absolute() else cfg.root / prompt
    template = load_prompt_template(prompt)
    model = str(cfg.get("llm", "model", "")).strip()
    prompt_ver = extract_prompt_ver(template, fallback=str(cfg.get("llm", "prompt_ver", "v1")))
    return {
        "template": template,
        "model": model,
        "prompt_ver": prompt_ver,
        "params": {"temperature": float(cfg.get("llm", "temperature", 0.0))},
        "keywords_weight": float(cfg.get("qe", "llm_keywords_weight", 0.6)),
        "cache_dir": ensure_not_demo_cache(cfg.path("qe", "llm_cache_dir")),
        "output": cfg.path("qe", "expansion_dir") / f"llm__{model}__{prompt_ver}.jsonl",
    }


def prf_settings(cfg: Any, method: str) -> dict[str, Any]:
    """Rocchio／RM3 expander 的參數與輸出檔名：與 `qe rocchio`／`qe rm3` 的預設相同。"""
    prefix = "rocchio" if method == "rocchio" else "rm3"
    kw: dict[str, Any] = {
        "fb_docs": int(cfg.get("qe", f"{prefix}_fb_docs", 10)),
        "fb_terms": int(cfg.get("qe", f"{prefix}_fb_terms", 20)),
        "feedback_model": str(cfg.get("qe", "feedback_model", "bm25")),
    }
    if method == "rocchio":
        kw["gamma"] = float(cfg.get("qe", "rocchio_gamma", 0.0))
    out = cfg.path("qe", "expansion_dir") / f"{method}__d{kw['fb_docs']}_t{kw['fb_terms']}.jsonl"
    return {"kwargs": kw, "output": out}


def expansion_path(cfg: Any, method: str) -> Path:
    return llm_settings(cfg)["output"] if method == "llm" else prf_settings(cfg, method)["output"]


# ---------- 步驟 0：前置檢查 ----------

def missing_cache(cfg: Any, queries: list[Mapping[str, str]]) -> list[str]:
    """正式快取中缺少的 qid（key 的算法同 B 的 `build_llm_expansions_from_cache`）。"""
    from qe_ir.expansion.llm import DiskCache, cache_key, render_prompt

    s = llm_settings(cfg)
    cache = DiskCache(s["cache_dir"])
    return [str(q["qid"]) for q in queries
            if not cache.exists(cache_key(s["model"], render_prompt(s["template"], str(q["query"])), s["params"]))]


def preflight(cfg: Any) -> list[str]:
    """步驟 0；回傳要印出的訊息。失敗 → StepError。"""
    from qe_ir.data import wands

    step = "0 前置檢查"
    raw_dir = cfg.path("data", "raw_dir")
    expected = {str(k): str(v) for k, v in (cfg.get("data", "raw_blob_sha1") or {}).items()}
    for name in dict.fromkeys([*RAW_FILES, *expected]):
        path = raw_dir / name
        if not path.is_file():
            raise StepError(step, f"找不到原始檔 {path}",
                            "依 README「快速開始」第 2 步下載 WANDS（commit 3b74dcf）到 [data] raw_dir")
        if name in expected and git_blob_sha1(path) != expected[name]:
            raise StepError(step, f"{path} 的 git blob SHA-1 為 {git_blob_sha1(path)}，"
                                  f"與 [data] raw_blob_sha1 的 {expected[name]} 不符",
                            "重新下載該檔（README「快速開始」第 2 步），不要手動修改原始檔")
    msgs = [f"原始檔 {len(set(RAW_FILES) | set(expected))} 個齊全，git blob SHA-1 符合 {len(expected)} 個"]

    try:
        settings = llm_settings(cfg)
    except ValueError as exc:  # ensure_not_demo_cache
        raise StepError(step, f"[qe] llm_cache_dir 指向 demo 快取：{exc}",
                        "把 [qe] llm_cache_dir 改回正式快取的位置；評估流程禁止讀取 llm_demo（CONTRACTS §9-7）") from exc
    if not settings["model"]:
        raise StepError(step, "[llm] model 為空", "在 config.toml 的 [llm] 填入產生正式快取時的 model")
    cache_dir = settings["cache_dir"]
    queries = wands.build_queries(wands.read_raw(raw_dir / "query.csv"))
    missing = missing_cache(cfg, queries) if cache_dir.is_dir() else [str(q["qid"]) for q in queries]
    if missing:
        sample = "、".join(missing[:5]) + ("…" if len(missing) > 5 else "")
        raise StepError(step, f"缺少 LLM 正式快取：{cache_dir}（[qe] llm_cache_dir）缺 {len(missing)}/{len(queries)} 筆"
                              f"（qid {sample}）",
                        "把正式快取放到上述位置，取得方式見 README「重現」；reproduce 不會呼叫 LLM API，也不會改讀 demo 快取")
    msgs.append(f"LLM 正式快取 {len(queries)}/{len(queries)} 筆（{cache_dir}；model {settings['model']}、"
                f"prompt {settings['prompt_ver']}）")
    return msgs


# ---------- 步驟 1～7 ----------

def build_data(cfg: Any) -> list[str]:
    from qe_ir.data import wands

    raw_dir, out_dir = cfg.path("data", "raw_dir"), cfg.path("data", "processed_dir")
    summary = wands.build(cfg, raw_dir, out_dir)
    results = wands.validate(out_dir, cfg.get("eval", "grade_map"), cfg.get("eval", "binary_threshold"))
    fails = [f"{name}：{detail}" for level, name, detail in results if level == wands.FAIL]
    if fails:
        raise StepError("1 data build＋validate", "validate 有 FAIL：" + "；".join(fails),
                        "確認原始檔與 [data] 設定（README「資料」）")
    warns = sum(1 for r in results if r[0] == wands.WARN)
    return [f"queries {summary['queries']}、文件 {summary['documents']}、qrels {summary['qrels']['pairs']} 筆 → {out_dir}；"
            f"validate 0 FAIL、{warns} WARN"]


def ensure_index(cfg: Any, force: bool) -> list[str]:
    import json

    from qe_ir.engine.analyze import analyzer_from_config
    from qe_ir.engine.index import build_from_corpus, default_index_dir
    from qe_ir.experiments.runs import file_sha256

    corpus = cfg.path("data", "processed_dir") / "corpus.jsonl"
    out = default_index_dir(cfg, analyzer_from_config(cfg).version)
    reason = "強制重建（--force）" if force else "索引不存在"
    if out.is_dir() and not force:
        try:
            recorded = json.loads((out / "meta.json").read_text(encoding="utf-8"))["corpus"]["sha256"]
        except (OSError, ValueError, KeyError, TypeError):
            recorded = None
        if recorded == file_sha256(corpus):
            return [f"[跳過] {out}：已存在且 corpus sha256 相同"]
        reason = "corpus sha256 與索引 meta 不同" if recorded else "索引 meta 不完整"
    t0 = time.perf_counter()
    build_from_corpus(corpus, cfg).save(out, overwrite=out.exists())
    return [f"[建立] {out}（{reason}；{time.perf_counter() - t0:.1f} s）"]


def ranking_runs(cfg: Any, force: bool) -> list[str]:
    from qe_ir.experiments import rank_experiments as rx
    from qe_ir.experiments import runs

    msgs: list[str] = []
    try:
        runs.run_grid(cfg, out_dir=cfg.path("paths", "runs_dir"),
                      queries_path=cfg.path("data", "processed_dir") / QUERIES_FILE,
                      only=rx.model_runs(cfg), force=force, log=msgs.append)
    except (ValueError, FileNotFoundError) as exc:
        raise StepError("3 排序模型 run", str(exc), "確認 [rank_report] model_runs 與 [[experiments]] 一致") from exc
    return msgs


def expansions(cfg: Any, engine: Any, queries: list[Mapping[str, str]]) -> dict[str, Path]:
    from qe_ir.expansion.llm import DiskCache, build_llm_expansions_from_cache, ensure_not_demo_cache
    from qe_ir.expansion.prf import RM3Expander, RocchioExpander

    out: dict[str, Path] = {}
    for method, cls in (("rocchio", RocchioExpander), ("rm3", RM3Expander)):
        s = prf_settings(cfg, method)
        path = ensure_not_demo_cache(s["output"])
        cls(engine, **s["kwargs"]).expand_batch(queries, path)
        out[method] = path
    s = llm_settings(cfg)
    build_llm_expansions_from_cache(queries, DiskCache(s["cache_dir"]), ensure_not_demo_cache(s["output"]),
                                    model=s["model"], prompt_template=s["template"], prompt_ver=s["prompt_ver"],
                                    params=s["params"], keywords_weight=s["keywords_weight"])
    out["llm"] = s["output"]
    return out


def qe_run_files(cfg: Any, engine: Any, exp_paths: Mapping[str, Path]) -> list[str]:
    from qe_ir.experiments import rank_experiments as rx
    from qe_ir.expansion.qe import run_qe

    msgs = []
    for name in rx.qe_runs(cfg):
        method = rx.qe_method(name)
        lam = rx.qe_lambda(cfg, method)
        trec, _ = run_qe(engine, exp_paths[method], name, lam=lam, model=name.split("__")[1], cfg=cfg,
                         runs_dir=cfg.path("paths", "runs_dir"), depth=int(cfg.get("output", "depth")))
        msgs.append(f"{name}（λ = {lam:g}）→ {trec}")
    return msgs


def run_eval(cfg: Any) -> list[str]:
    """同 `eval` 子命令的預設：runs_dir 全部 run → per_query.csv、metrics.csv、summary.md。"""
    from qe_ir.evaluation import evaluate as ev

    ecfg = ev.eval_settings(cfg)
    run_paths = sorted(cfg.path("paths", "runs_dir").glob("*.trec"))
    qrels = ev.load_qrels_dict(cfg.path("data", "processed_dir") / "qrels.tsv")
    means, per_q = ev.evaluate_runs(run_paths, qrels, depth=int(cfg.get("output", "depth")),
                                    binary_threshold=int(ecfg["binary_threshold"]), map_depth=int(ecfg["map_depth"]))
    out_dir = Path(ecfg["eval_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    ev.write_per_query_csv(out_dir / "per_query.csv", per_q)
    ev.write_metrics_csv(out_dir / "metrics.csv", means)
    baseline = next((r for r in sorted(means) if "__bm25__none__" in r), None)
    md = ev.format_markdown_table(means, per_q, baseline=baseline, sig_method=ecfg["sig_test"],
                                  mtc_method=ecfg["mtc_method"], alpha=float(ecfg["alpha"]),
                                  seed=int(cfg.get("output", "seed")))
    (out_dir / "summary.md").write_text(md + "\n", encoding="utf-8")
    return [f"{len(run_paths)} 個 run → {out_dir}/metrics.csv、per_query.csv、summary.md"]


def results_table(cfg: Any) -> list[str]:
    import contextlib
    import io

    from qe_ir.experiments import rank_experiments as rx

    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        rc = rx.write_results(cfg)
    if rc != 0:
        raise StepError("7 總表", err.getvalue().strip() or f"rank-report results 回傳 {rc}",
                        "依訊息修正後重跑 reproduce")
    tables = Path(rx.ev.eval_settings(cfg)["eval_dir"]) / "tables"
    return [f"→ {tables}/results.csv、results.md；{cfg.path('paths', 'results_report')}"]


# ---------- 主流程 ----------

def reproduce(cfg: Any, *, force: bool = False, check_only: bool = False,
              log: Callable[[str], Any] = print) -> None:
    """依序執行步驟 0～7；失敗 → StepError（已執行的步驟產物保留）。"""
    from qe_ir.core import api
    from qe_ir.data import wands

    def step(n: int, title: str, fn: Callable[[], list[str]]) -> None:
        t0 = time.perf_counter()
        log(f"[{n}/{STEPS}] {title}")
        try:
            msgs = fn()
        except StepError:
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            raise StepError(f"{n} {title}", f"{type(exc).__name__}: {exc}", "依訊息修正後重跑 reproduce") from exc
        for m in msgs:
            log(f"    {m}")
        log(f"    （{time.perf_counter() - t0:.1f} s）")

    t_all = time.perf_counter()
    step(0, "前置檢查", lambda: preflight(cfg))
    if check_only:
        log("前置檢查通過（--check：不執行後續步驟）")
        return
    step(1, "data build＋validate", lambda: build_data(cfg))
    step(2, "index build", lambda: ensure_index(cfg, force))
    step(3, "排序模型 run（4 個）", lambda: ranking_runs(cfg, force))
    queries = wands.read_queries(cfg.path("data", "processed_dir") / QUERIES_FILE)
    engine = api.open_engine("index", cfg=cfg)
    paths: dict[str, Path] = {}

    def do_expansions() -> list[str]:
        paths.update(expansions(cfg, engine, queries))
        return [f"{m} → {p}" for m, p in paths.items()]

    step(4, "擴展檔（Rocchio、RM3；LLM 只讀正式快取）", do_expansions)
    step(5, "QE run（3 個）", lambda: qe_run_files(cfg, engine, paths))
    step(6, "eval", lambda: run_eval(cfg))
    step(7, "結果總表（rank-report results）", lambda: results_table(cfg))
    log(f"完成，共 {time.perf_counter() - t_all:.1f} s")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--force", action="store_true", help="重建索引並重跑 4 個排序模型 run（預設：已存在且一致則跳過）")
    parser.add_argument("--check", action="store_true", help="只執行前置檢查（原始檔、LLM 正式快取）")


def run(args: argparse.Namespace) -> int:
    from qe_ir.core.config import load_config

    cfg = load_config()
    try:
        reproduce(cfg, force=bool(args.force), check_only=bool(args.check))
    except StepError as exc:
        print(exc.report(), file=sys.stderr)
        return 1
    return 0
