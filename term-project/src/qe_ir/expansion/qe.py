"""Query expansion composer, runner, and `qe` CLI (T05-04, T05-07).

This module combines normalized `orig` and `expansion` term distributions with
`lambda` (`final = lam * orig + (1 - lam) * expansion`) and exposes the `qe`
subcommand (`llm-generate`, `rocchio`, `rm3`, `run`).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from qe_ir.core import api

from qe_ir.experiments import runs
from qe_ir.core.config import Config, get_config
from qe_ir.evaluation.evaluate import evaluate_run, load_qrels_dict
from qe_ir.expansion.llm import (
    CachedLLMClient,
    DiskCache,
    OpenAICompatClient,
    build_llm_expansions_from_cache,
    ensure_not_demo_cache,
    extract_prompt_ver,
    generate_batch,
    load_prompt_template,
    normalize_weights,
    postprocess_llm_raw,
    resolve_api_key,
)
from qe_ir.expansion.prf import RM3Expander, RocchioExpander

HELP = "Query expansion (llm-generate / rocchio / rm3 / run / bonus)"


def _validate_weights(weights: Mapping[str, float], name: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for term, raw_w in weights.items():
        if not isinstance(term, str) or not term:
            raise ValueError(f"{name} contains empty or non-string term: {term!r}")
        if isinstance(raw_w, bool) or not isinstance(raw_w, (int, float)):
            raise ValueError(f"{name}[{term!r}] must be numeric, got {raw_w!r}")
        w = float(raw_w)
        if not math.isfinite(w) or w < 0.0:
            raise ValueError(f"{name}[{term!r}] must be finite and non-negative, got {w!r}")
        if w > 0.0:
            out[term] = w
    return out


def compose(
    orig: Mapping[str, float],
    expansion: Mapping[str, float],
    lam: float,
) -> dict[str, float]:
    """Compose `final = lam * orig + (1 - lam) * expansion`.

    If either distribution is empty, returns a copy of the non-empty one (avoiding
    weight collapse when a query has no feedback results or no original terms).
    """
    if isinstance(lam, bool) or not isinstance(lam, (int, float)) or not math.isfinite(lam):
        raise ValueError(f"lam must be a finite number in [0, 1], got {lam!r}")
    lam_f = float(lam)
    if not (0.0 <= lam_f <= 1.0):
        raise ValueError(f"lam must be in [0, 1], got {lam_f}")

    orig_clean = _validate_weights(orig, "orig")
    exp_clean = _validate_weights(expansion, "expansion")

    if not orig_clean and not exp_clean:
        return {}
    if not exp_clean:
        return dict(sorted(orig_clean.items()))
    if not orig_clean:
        return dict(sorted(exp_clean.items()))

    one_minus = 1.0 - lam_f
    merged: dict[str, float] = {}
    for term in set(orig_clean) | set(exp_clean):
        val = lam_f * orig_clean.get(term, 0.0) + one_minus * exp_clean.get(term, 0.0)
        if val > 0.0:
            merged[term] = val
    return dict(sorted(merged.items()))


# ---------- Expansion loading, runner, and CLI (T05-07) ----------

def _load_queries_tsv(path: Path | str) -> list[dict[str, str]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    header = lines[0].split("\t")
    rows: list[dict[str, str]] = []
    for line in lines[1:]:
        if not line.strip():
            continue
        cols = line.split("\t")
        cols += [""] * (len(header) - len(cols))
        rows.append(dict(zip(header, cols)))
    return rows


def load_expansions_jsonl(
    path: Path | str,
    *,
    expected_analyzer_ver: str | None = None,
) -> list[dict[str, Any]]:
    """Load expansion JSONL, blocking `llm_demo` paths and stale `analyzer_ver`."""
    p = ensure_not_demo_cache(path)
    records: list[dict[str, Any]] = []
    with p.open(encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            rec = json.loads(line)
            qid = rec.get("qid")
            if qid is None:
                raise ValueError(f"Expansion line {line_no} in {p} has null qid (demo-only record)")
            meta = rec.get("meta") or {}
            if expected_analyzer_ver is not None and meta.get("analyzer_ver") != expected_analyzer_ver:
                raise ValueError(
                    f"Expansion analyzer_ver mismatch at line {line_no} in {p}: "
                    f"got {meta.get('analyzer_ver')!r}, expected {expected_analyzer_ver!r}"
                )
            records.append(rec)
    return records


def run_qe(
    engine: Any,
    expansion_path: Path | str,
    run_name: str,
    *,
    lam: float,
    model: str = "bm25",
    cfg: Config | None = None,
    runs_dir: Path | str | None = None,
    depth: int | None = None,
    extra_inputs: Sequence[Path | str] = (),
) -> tuple[Path, Path]:
    """Compose expanded queries, run retrieval, and write TREC run + meta."""
    cfg = cfg or get_config()
    exp_path = ensure_not_demo_cache(expansion_path)
    records = load_expansions_jsonl(exp_path, expected_analyzer_ver=engine.analyzer_ver)

    out_dir = Path(runs_dir) if runs_dir is not None else cfg.path("paths", "runs_dir")
    out_depth = int(depth if depth is not None else cfg.get("output", "depth", 1000))

    results: dict[str, list[tuple[str, float]]] = {}
    method = records[0].get("method", "unknown") if records else "unknown"
    for rec in records:
        qid = str(rec["qid"])
        final_q = compose(rec.get("orig", {}), rec.get("expansion", {}), lam)
        results[qid] = engine.search(final_q, model, k=out_depth) if final_q else []

    trec_path = runs.write_run(runs.run_path(out_dir, run_name), results, run_name, depth=out_depth)
    meta = runs.build_meta(
        run_name,
        cfg.data,
        int(cfg.get("output", "seed", 42)),
        engine.analyzer_ver,
        inputs=[exp_path, *extra_inputs],
        root=cfg.root,
        extra={"model": model, "qe": method, "lambda": lam},
    )
    meta_file = runs.write_meta(trec_path, meta)
    return trec_path, meta_file


def add_arguments(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="qe_cmd", required=True)

    p_llm = sub.add_parser("llm-generate", help="Generate LLM expansions with formal cache")
    p_llm.add_argument("--queries", default=None, help="Path to queries.tsv")
    p_llm.add_argument("--prompt", default="src/prompts/v1_qe_expand.txt")
    p_llm.add_argument("--model", default=None)
    p_llm.add_argument("--cache-dir", default=None)
    p_llm.add_argument("--output", default=None)
    p_llm.add_argument("--dry-run", action="store_true")
    p_llm.add_argument("--postprocess-only", action="store_true")
    p_llm.add_argument("--failure-log", default=None)

    p_roc = sub.add_parser("rocchio", help="Generate Rocchio PRF expansion JSONL")
    p_roc.add_argument("--engine", choices=("stub", "index"), default="index")
    p_roc.add_argument("--queries", default=None)
    p_roc.add_argument("--output", default=None)
    p_roc.add_argument("--fb-docs", type=int, default=None)
    p_roc.add_argument("--fb-terms", type=int, default=None)
    p_roc.add_argument("--gamma", type=float, default=None)

    p_rm3 = sub.add_parser("rm3", help="Generate RM3 PRF expansion JSONL")
    p_rm3.add_argument("--engine", choices=("stub", "index"), default="index")
    p_rm3.add_argument("--queries", default=None)
    p_rm3.add_argument("--output", default=None)
    p_rm3.add_argument("--fb-docs", type=int, default=None)
    p_rm3.add_argument("--fb-terms", type=int, default=None)

    p_run = sub.add_parser("run", help="Run retrieval from an expansion JSONL")
    p_run.add_argument("--engine", choices=("stub", "index"), default="index")
    p_run.add_argument("--expansions", required=True)
    p_run.add_argument("--run-name", required=True)
    p_run.add_argument("--model", choices=api.MODELS, default="bm25")
    p_run.add_argument("--lambda", dest="lam", type=float, required=True)
    p_run.add_argument("--runs-dir", default=None)
    p_run.add_argument("--depth", type=int, default=None)

    p_bonus = sub.add_parser("bonus", help="Run T05 bonus sensitivity/ablation/stacking experiments")
    p_bonus.add_argument("--engine", choices=("stub", "index"), default="index")
    p_bonus.add_argument("--queries", default=None)
    p_bonus.add_argument("--qrels", default=None)
    p_bonus.add_argument("--baseline-run", default=None)
    p_bonus.add_argument("--rocchio-exp", default=None)
    p_bonus.add_argument("--rm3-exp", default=None)
    p_bonus.add_argument("--llm-exp", default=None)
    p_bonus.add_argument("--out-dir", default="output/eval/bonus")
    p_bonus.add_argument("--runs-dir", default="output/runs")
    p_bonus.add_argument("--write-runs", action="store_true")
    p_bonus.add_argument(
        "--only",
        nargs="+",
        choices=("t05-09", "t05-10", "t05-11", "t05-13", "t05-14"),
        default=None,
    )


# ---------- Bonus sensitivity, ablation, and stacking experiments (T05-09..14) ----------

def _eval_composed(
    engine: Any,
    queries: Sequence[Mapping[str, str]],
    exp_by_qid: Mapping[str, Mapping[str, Any]],
    qrels: Mapping[str, Mapping[str, int]],
    base_ndcg: float,
    *,
    lam: float,
    model: str = "bm25",
    depth: int = 1000,
    write_runs: bool = False,
    runs_dir: Path | str | None = None,
    run_name: str | None = None,
    cfg: Config | None = None,
    inputs: Sequence[Path | str] = (),
    extra: Mapping[str, Any] | None = None,
) -> dict[str, float]:
    """Compose queries with `lam`, search, evaluate (D-36), and optionally write run+meta."""
    results: dict[str, list[tuple[str, float]]] = {}
    for row in queries:
        qid = str(row["qid"])
        rec = exp_by_qid.get(qid)
        fq = compose(rec.get("orig", {}), rec.get("expansion", {}), lam) if rec else {}
        results[qid] = engine.search(fq, model, k=depth) if fq else []

    means, _ = evaluate_run(results, qrels)
    ndcg = means["ndcg@10"]
    metrics = {
        "ndcg@10": round(ndcg, 6),
        "recall@100": round(means["recall@100"], 6),
        "map@1000": round(means["map@1000"], 6),
        "judged@10": round(means["judged@10"], 6),
        "delta_ndcg@10": round(ndcg - float(base_ndcg), 6),
    }

    if write_runs and runs_dir is not None and run_name:
        active_cfg = cfg or get_config()
        trec_path = runs.write_run(runs.run_path(runs_dir, run_name), results, run_name, depth=depth)
        meta = runs.build_meta(
            run_name,
            active_cfg.data,
            int(active_cfg.get("output", "seed", 42)),
            engine.analyzer_ver,
            inputs=inputs,
            root=active_cfg.root,
            extra={"model": model, "lambda": lam, **dict(extra or {})},
        )
        runs.write_meta(trec_path, meta)

    return metrics


def run_lambda_sensitivity(
    engine: Any,
    queries: Sequence[Mapping[str, str]],
    qrels: Mapping[str, Mapping[str, int]],
    base_ndcg: float,
    method_expansions: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    lambdas: Sequence[float] = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8),
    model: str = "bm25",
    depth: int = 1000,
    write_runs: bool = False,
    runs_dir: Path | str | None = None,
    dataset: str = "wands",
    cfg: Config | None = None,
) -> list[dict[str, Any]]:
    """T05-09: Sweep `lambda` across precomputed expansion distributions."""
    rows: list[dict[str, Any]] = []
    for method, records in method_expansions.items():
        exp_by_qid = {str(rec["qid"]): rec for rec in records}
        for lam in lambdas:
            lam_f = float(lam)
            run_name = f"{dataset}__{model}__{method}__lam{lam_f:g}"
            metrics = _eval_composed(
                engine,
                queries,
                exp_by_qid,
                qrels,
                base_ndcg,
                lam=lam_f,
                model=model,
                depth=depth,
                write_runs=write_runs,
                runs_dir=runs_dir,
                run_name=run_name,
                cfg=cfg,
                extra={"qe": method, "experiment": "t05-09"},
            )
            rows.append({"method": method, "lambda": lam_f, **metrics})
    return rows


def run_prf_sensitivity(
    engine: Any,
    queries: Sequence[Mapping[str, str]],
    qrels: Mapping[str, Mapping[str, int]],
    base_ndcg: float,
    method: str,
    *,
    fb_docs_list: Sequence[int] = (5, 10, 20),
    fb_terms_list: Sequence[int] = (10, 20, 30),
    lam: float | None = None,
    gamma: float = 0.0,
    model: str = "bm25",
    depth: int = 1000,
    write_runs: bool = False,
    runs_dir: Path | str | None = None,
    dataset: str = "wands",
    cfg: Config | None = None,
) -> list[dict[str, Any]]:
    """T05-10 (RM3) / T05-11 (Rocchio): Grid over `(fb_docs, fb_terms)`."""
    if method not in ("rm3", "rocchio"):
        raise ValueError(f"Unsupported PRF method: {method!r}; expected 'rm3' or 'rocchio'")
    lam_f = float(lam if lam is not None else (0.5 if method == "rm3" else 0.6))
    exp_id = "t05-10" if method == "rm3" else "t05-11"
    rows: list[dict[str, Any]] = []
    for fb_docs in fb_docs_list:
        for fb_terms in fb_terms_list:
            if method == "rm3":
                expander: RM3Expander | RocchioExpander = RM3Expander(
                    engine, fb_docs=int(fb_docs), fb_terms=int(fb_terms)
                )
            else:
                expander = RocchioExpander(
                    engine, fb_docs=int(fb_docs), fb_terms=int(fb_terms), gamma=float(gamma)
                )
            records = expander.expand_batch(queries)
            exp_by_qid = {str(rec["qid"]): rec for rec in records}
            run_name = f"{dataset}__{model}__{method}__d{int(fb_docs)}_t{int(fb_terms)}_lam{lam_f:g}"
            metrics = _eval_composed(
                engine,
                queries,
                exp_by_qid,
                qrels,
                base_ndcg,
                lam=lam_f,
                model=model,
                depth=depth,
                write_runs=write_runs,
                runs_dir=runs_dir,
                run_name=run_name,
                cfg=cfg,
                extra={
                    "qe": method,
                    "fb_docs": int(fb_docs),
                    "fb_terms": int(fb_terms),
                    "gamma": float(gamma),
                    "experiment": exp_id,
                },
            )
            rows.append(
                {
                    "fb_docs": int(fb_docs),
                    "fb_terms": int(fb_terms),
                    "lambda": lam_f,
                    **metrics,
                }
            )
    return rows


def run_llm_ablation(
    engine: Any,
    queries: Sequence[Mapping[str, str]],
    qrels: Mapping[str, Mapping[str, int]],
    base_ndcg: float,
    llm_expansions: Sequence[Mapping[str, Any]],
    *,
    variants: Sequence[tuple[str, float]] = (
        ("keywords_only", 1.0),
        ("pseudo_doc_only", 0.0),
        ("both_0.6_0.4", 0.6),
    ),
    lam: float = 0.5,
    model: str = "bm25",
    depth: int = 1000,
    write_runs: bool = False,
    runs_dir: Path | str | None = None,
    dataset: str = "wands",
    cfg: Config | None = None,
) -> list[dict[str, Any]]:
    """T05-13: Re-weight existing LLM `raw` outputs with zero API calls."""
    lam_f = float(lam)
    rows: list[dict[str, Any]] = []
    for variant, kw_w in variants:
        kw_wf = float(kw_w)
        exp_by_qid = {
            str(rec["qid"]): {
                "orig": rec.get("orig", {}),
                "expansion": postprocess_llm_raw(rec.get("raw") or "", keywords_weight=kw_wf),
            }
            for rec in llm_expansions
        }
        run_name = f"{dataset}__{model}__llm__{variant}_lam{lam_f:g}"
        metrics = _eval_composed(
            engine,
            queries,
            exp_by_qid,
            qrels,
            base_ndcg,
            lam=lam_f,
            model=model,
            depth=depth,
            write_runs=write_runs,
            runs_dir=runs_dir,
            run_name=run_name,
            cfg=cfg,
            extra={
                "qe": "llm",
                "variant": variant,
                "keywords_weight": kw_wf,
                "experiment": "t05-13",
            },
        )
        rows.append({"variant": variant, "keywords_weight": kw_wf, "lambda": lam_f, **metrics})
    return rows


def run_llm_rm3_stacking(
    engine: Any,
    queries: Sequence[Mapping[str, str]],
    qrels: Mapping[str, Mapping[str, int]],
    base_ndcg: float,
    llm_expansions: Sequence[Mapping[str, Any]],
    rm3_expansions: Sequence[Mapping[str, Any]],
    *,
    w_llm_list: Sequence[float] = (0.3, 0.5, 0.7),
    lam: float = 0.5,
    model: str = "bm25",
    depth: int = 1000,
    write_runs: bool = False,
    runs_dir: Path | str | None = None,
    dataset: str = "wands",
    cfg: Config | None = None,
) -> list[dict[str, Any]]:
    """T05-14: Linearly mix LLM and RM3 expansion distributions before composing."""
    lam_f = float(lam)
    llm_by_qid = {str(rec["qid"]): rec for rec in llm_expansions}
    rm3_by_qid = {str(rec["qid"]): rec for rec in rm3_expansions}
    rows: list[dict[str, Any]] = []
    for w_llm in w_llm_list:
        w_llm_f = float(w_llm)
        if not (0.0 <= w_llm_f <= 1.0):
            raise ValueError(f"w_llm must be in [0, 1], got {w_llm_f}")
        w_rm3_f = round(1.0 - w_llm_f, 6)
        exp_by_qid: dict[str, dict[str, Any]] = {}
        for row in queries:
            qid = str(row["qid"])
            lrec = llm_by_qid.get(qid)
            rrec = rm3_by_qid.get(qid)
            orig = (lrec or rrec or {}).get("orig", {})
            l_exp = (lrec or {}).get("expansion", {})
            r_exp = (rrec or {}).get("expansion", {})
            mixed: dict[str, float] = {}
            for term in set(l_exp) | set(r_exp):
                val = w_llm_f * float(l_exp.get(term, 0.0)) + w_rm3_f * float(r_exp.get(term, 0.0))
                if val > 0.0:
                    mixed[term] = val
            exp_by_qid[qid] = {"orig": orig, "expansion": normalize_weights(mixed)}
        run_name = f"{dataset}__{model}__llm_rm3__w{w_llm_f:g}_lam{lam_f:g}"
        metrics = _eval_composed(
            engine,
            queries,
            exp_by_qid,
            qrels,
            base_ndcg,
            lam=lam_f,
            model=model,
            depth=depth,
            write_runs=write_runs,
            runs_dir=runs_dir,
            run_name=run_name,
            cfg=cfg,
            extra={
                "qe": "llm_rm3",
                "w_llm": w_llm_f,
                "w_rm3": w_rm3_f,
                "experiment": "t05-14",
            },
        )
        rows.append({"w_llm": w_llm_f, "w_rm3": w_rm3_f, "lambda": lam_f, **metrics})
    return rows


def _write_rows_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys()) if rows else []
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        if fieldnames:
            writer.writeheader()
            writer.writerows(rows)
    return path


def _default_queries_path(cfg: Config) -> Path:
    return cfg.path("data", "processed_dir") / "queries.tsv"


def run(args: argparse.Namespace) -> int:
    cfg = get_config()
    cmd = args.qe_cmd

    if cmd == "llm-generate":
        queries_path = Path(args.queries) if args.queries else _default_queries_path(cfg)
        queries = _load_queries_tsv(queries_path)
        prompt_path = Path(args.prompt)
        if not prompt_path.is_absolute():
            prompt_path = cfg.root / prompt_path
        tpl = load_prompt_template(prompt_path)
        prompt_ver = extract_prompt_ver(tpl, fallback=str(cfg.get("llm", "prompt_ver", "v1")))
        model = str(args.model or cfg.get("llm", "model", "")).strip()
        if not model:
            print("error: [llm].model is empty; set it in config.toml or pass --model", file=sys.stderr)
            return 2
        cache_dir = Path(args.cache_dir) if args.cache_dir else cfg.root / cfg.get("qe", "llm_cache_dir", "output/cache/llm")
        cache = DiskCache(cache_dir)
        params = {"temperature": float(cfg.get("llm", "temperature", 0.0))}
        kw_weight = float(cfg.get("qe", "llm_keywords_weight", 0.6))
        out_path = (
            Path(args.output)
            if args.output
            else cfg.root / cfg.get("qe", "expansion_dir", "output/expansions") / f"llm__{model}__{prompt_ver}.jsonl"
        )
        if not args.postprocess_only:
            api_key = "" if args.dry_run else resolve_api_key(cfg)
            raw_client = OpenAICompatClient(api_key, base_url=str(cfg.get("llm", "base_url")))
            cached_client = CachedLLMClient(
                raw_client,
                cache,
                max_retries=int(cfg.get("llm", "max_retries", 3)),
                rate_limit_rpm=float(cfg.get("llm", "rate_limit_rpm", 15)),
            )
            res = generate_batch(
                queries,
                cached_client,
                model=model,
                prompt_template=tpl,
                params=params,
                dry_run=bool(args.dry_run),
                max_budget_usd=float(cfg.get("llm", "max_budget_usd", 0.0)),
                failure_log_path=args.failure_log,
            )
            print(
                f"total={res.total} cache_hits={res.cache_hits} pending={res.pending} "
                f"generated={res.generated} failed={len(res.failures)} "
                f"est_tokens={res.estimated_tokens} est_cost_usd={res.estimated_cost_usd:.6f}"
            )
            if args.dry_run:
                return 0
            if res.stopped_for_budget:
                print("error: stopped due to budget limit", file=sys.stderr)
                return 1
            if res.failures:
                print(f"error: {len(res.failures)} queries failed", file=sys.stderr)
                return 1
        build_llm_expansions_from_cache(
            queries,
            cache,
            out_path,
            model=model,
            prompt_template=tpl,
            prompt_ver=prompt_ver,
            params=params,
            keywords_weight=kw_weight,
        )
        print(f"wrote {out_path}")
        return 0

    if cmd == "rocchio":
        engine = api.open_engine(args.engine, cfg=cfg)
        queries_path = Path(args.queries) if args.queries else _default_queries_path(cfg)
        queries = _load_queries_tsv(queries_path)
        expander = RocchioExpander(
            engine,
            fb_docs=args.fb_docs if args.fb_docs is not None else int(cfg.get("qe", "rocchio_fb_docs", 10)),
            fb_terms=args.fb_terms if args.fb_terms is not None else int(cfg.get("qe", "rocchio_fb_terms", 20)),
            gamma=args.gamma if args.gamma is not None else float(cfg.get("qe", "rocchio_gamma", 0.0)),
            feedback_model=str(cfg.get("qe", "feedback_model", "bm25")),
        )
        out_path = (
            Path(args.output)
            if args.output
            else cfg.root / cfg.get("qe", "expansion_dir", "output/expansions") / f"rocchio__d{expander.fb_docs}_t{expander.fb_terms}.jsonl"
        )
        expander.expand_batch(queries, out_path)
        print(f"wrote {out_path}")
        return 0

    if cmd == "rm3":
        engine = api.open_engine(args.engine, cfg=cfg)
        queries_path = Path(args.queries) if args.queries else _default_queries_path(cfg)
        queries = _load_queries_tsv(queries_path)
        expander = RM3Expander(
            engine,
            fb_docs=args.fb_docs if args.fb_docs is not None else int(cfg.get("qe", "rm3_fb_docs", 10)),
            fb_terms=args.fb_terms if args.fb_terms is not None else int(cfg.get("qe", "rm3_fb_terms", 20)),
            feedback_model=str(cfg.get("qe", "feedback_model", "bm25")),
        )
        out_path = (
            Path(args.output)
            if args.output
            else cfg.root / cfg.get("qe", "expansion_dir", "output/expansions") / f"rm3__d{expander.fb_docs}_t{expander.fb_terms}.jsonl"
        )
        expander.expand_batch(queries, out_path)
        print(f"wrote {out_path}")
        return 0

    if cmd == "run":
        engine = api.open_engine(args.engine, cfg=cfg)
        trec_path, meta_file = run_qe(
            engine,
            args.expansions,
            args.run_name,
            lam=args.lam,
            model=args.model,
            cfg=cfg,
            runs_dir=args.runs_dir,
            depth=args.depth,
        )
        print(f"wrote {trec_path} and {meta_file}")
        return 0

    if cmd == "bonus":
        queries_path = Path(args.queries) if args.queries else _default_queries_path(cfg)
        qrels_path = Path(args.qrels) if args.qrels else cfg.path("data", "processed_dir") / "qrels.tsv"
        out_dir = Path(args.out_dir)
        runs_dir = Path(args.runs_dir)
        depth = int(cfg.get("output", "depth", 1000))
        dataset = str(cfg.get("data", "dataset", "wands"))
        baseline_path = (
            Path(args.baseline_run)
            if args.baseline_run
            else runs.run_path(runs_dir, f"{dataset}__bm25__none__base")
        )
        selected = set(args.only) if args.only else {"t05-09", "t05-10", "t05-11", "t05-13", "t05-14"}

        engine = api.open_engine(args.engine, cfg=cfg)
        queries = _load_queries_tsv(queries_path)
        qrels = load_qrels_dict(qrels_path)
        base_results = runs.read_run(baseline_path, depth=depth)
        base_means, _ = evaluate_run(base_results, qrels)
        base_ndcg = base_means["ndcg@10"]

        exp_dir = cfg.root / cfg.get("qe", "expansion_dir", "output/expansions")
        rocchio_records: list[dict[str, Any]] | None = None
        rm3_records: list[dict[str, Any]] | None = None
        llm_records: list[dict[str, Any]] | None = None

        def _get_rocchio() -> list[dict[str, Any]]:
            nonlocal rocchio_records
            if rocchio_records is None:
                p = (
                    Path(args.rocchio_exp)
                    if args.rocchio_exp
                    else exp_dir / f"rocchio__d{int(cfg.get('qe', 'rocchio_fb_docs', 10))}_t{int(cfg.get('qe', 'rocchio_fb_terms', 20))}.jsonl"
                )
                rocchio_records = load_expansions_jsonl(p, expected_analyzer_ver=engine.analyzer_ver)
            return rocchio_records

        def _get_rm3() -> list[dict[str, Any]]:
            nonlocal rm3_records
            if rm3_records is None:
                p = (
                    Path(args.rm3_exp)
                    if args.rm3_exp
                    else exp_dir / f"rm3__d{int(cfg.get('qe', 'rm3_fb_docs', 10))}_t{int(cfg.get('qe', 'rm3_fb_terms', 20))}.jsonl"
                )
                rm3_records = load_expansions_jsonl(p, expected_analyzer_ver=engine.analyzer_ver)
            return rm3_records

        def _get_llm() -> list[dict[str, Any]]:
            nonlocal llm_records
            if llm_records is None:
                if args.llm_exp:
                    p = Path(args.llm_exp)
                else:
                    llm_model = str(cfg.get("llm", "model", "")).strip()
                    prompt_ver = str(cfg.get("llm", "prompt_ver", "v1")).strip()
                    p = exp_dir / f"llm__{llm_model}__{prompt_ver}.jsonl"
                llm_records = load_expansions_jsonl(p, expected_analyzer_ver=engine.analyzer_ver)
            return llm_records

        common_kw = dict(
            depth=depth,
            write_runs=bool(args.write_runs),
            runs_dir=runs_dir,
            dataset=dataset,
            cfg=cfg,
        )

        if "t05-09" in selected:
            method_exps = {
                "rocchio": _get_rocchio(),
                "rm3": _get_rm3(),
                "llm": _get_llm(),
            }
            rows = run_lambda_sensitivity(engine, queries, qrels, base_ndcg, method_exps, **common_kw)
            csv_path = _write_rows_csv(out_dir / "t05_09_lambda_sensitivity.csv", rows)
            print(f"wrote {csv_path} ({len(rows)} rows)")

        if "t05-10" in selected:
            rows = run_prf_sensitivity(engine, queries, qrels, base_ndcg, "rm3", **common_kw)
            csv_path = _write_rows_csv(out_dir / "t05_10_rm3_sensitivity.csv", rows)
            print(f"wrote {csv_path} ({len(rows)} rows)")

        if "t05-11" in selected:
            rows = run_prf_sensitivity(engine, queries, qrels, base_ndcg, "rocchio", **common_kw)
            csv_path = _write_rows_csv(out_dir / "t05_11_rocchio_sensitivity.csv", rows)
            print(f"wrote {csv_path} ({len(rows)} rows)")

        if "t05-13" in selected:
            rows = run_llm_ablation(engine, queries, qrels, base_ndcg, _get_llm(), **common_kw)
            csv_path = _write_rows_csv(out_dir / "t05_13_llm_ablation.csv", rows)
            print(f"wrote {csv_path} ({len(rows)} rows)")

        if "t05-14" in selected:
            rows = run_llm_rm3_stacking(engine, queries, qrels, base_ndcg, _get_llm(), _get_rm3(), **common_kw)
            csv_path = _write_rows_csv(out_dir / "t05_14_llm_rm3_stacking.csv", rows)
            print(f"wrote {csv_path} ({len(rows)} rows)")

        return 0

    print(f"unknown qe subcommand: {cmd}", file=sys.stderr)
    return 2
