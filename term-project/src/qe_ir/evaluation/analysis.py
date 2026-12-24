"""Error analysis, feature slicing, case studies, and selective QE (T07-01~T07-07).

Reads evaluation outputs (`per_query.csv`), processed queries/qrels, expansion
JSONLs, and TREC run files. Text tokenization uses `api.analyze()` exclusively.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from qe_ir.core import api
from qe_ir.core import config as cfg_mod
from qe_ir.evaluation import evaluate as eval_mod

HELP = "Error analysis: per-query delta, query features, case studies, and bonus analyses"

PerQueryMap = dict[str, dict[str, dict[str, float]]]  # run_name -> metric -> qid -> value


def write_csv(
    path: Path | str,
    rows: Sequence[Mapping[str, Any]],
    fieldnames: Sequence[str] | None = None,
) -> Path:
    """Write a list of dict rows as UTF-8 CSV."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    cols = list(fieldnames) if fieldnames is not None else (list(rows[0].keys()) if rows else [])
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        if cols:
            writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return out


def load_per_query_csv(path: Path | str) -> PerQueryMap:
    """Load `output/eval/per_query.csv` (`run_name,qid,metric,value`)."""
    out: PerQueryMap = {}
    with Path(path).open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            out.setdefault(row["run_name"], {}).setdefault(row["metric"], {})[row["qid"]] = float(row["value"])
    return out


def classify_delta(delta: float, epsilon: float) -> str:
    """Classify per-query delta as `win`, `loss`, or `tie` using threshold `epsilon`."""
    if epsilon < 0:
        raise ValueError(f"epsilon must be >= 0, got {epsilon}")
    if delta >= epsilon - 1e-12:
        return "win"
    if delta <= -epsilon + 1e-12:
        return "loss"
    return "tie"


def compute_deltas(
    per_query: PerQueryMap,
    baseline_run: str,
    method_runs: Sequence[str] | None = None,
    *,
    metric: str = "ndcg@10",
    epsilon: float | None = None,
    cfg: cfg_mod.Config | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute per-query deltas and win/loss/tie summaries against `baseline_run`."""
    if baseline_run not in per_query:
        raise KeyError(f"Baseline run {baseline_run!r} not found in per_query data")
    base_scores = per_query[baseline_run].get(metric, {})
    if epsilon is None:
        epsilon = float(eval_mod.eval_settings(cfg)["win_tie_epsilon"])
    eps = float(epsilon)
    if eps < 0:
        raise ValueError(f"epsilon must be >= 0, got {eps}")

    targets = (
        list(method_runs)
        if method_runs is not None
        else sorted(r for r in per_query if r != baseline_run)
    )
    delta_rows: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []

    for run_name in targets:
        if run_name not in per_query:
            raise KeyError(f"Method run {run_name!r} not found in per_query data")
        meth_scores = per_query[run_name].get(metric, {})
        qids = sorted(set(base_scores) | set(meth_scores), key=str)
        wins = losses = ties = 0
        deltas: list[float] = []
        for qid in qids:
            b = float(base_scores.get(qid, 0.0))
            m = float(meth_scores.get(qid, 0.0))
            d = m - b
            outcome = classify_delta(d, eps)
            if outcome == "win":
                wins += 1
            elif outcome == "loss":
                losses += 1
            else:
                ties += 1
            deltas.append(d)
            delta_rows.append(
                {
                    "run_name": run_name,
                    "baseline_run": baseline_run,
                    "qid": qid,
                    "metric": metric,
                    "baseline_score": round(b, 6),
                    "method_score": round(m, 6),
                    "delta": round(d, 6),
                    "outcome": outcome,
                }
            )
        mean_d = sum(deltas) / len(deltas) if deltas else 0.0
        summary_rows.append(
            {
                "run_name": run_name,
                "baseline_run": baseline_run,
                "metric": metric,
                "n": len(qids),
                "epsilon": eps,
                "wins": wins,
                "losses": losses,
                "ties": ties,
                "mean_delta": round(mean_d, 6),
            }
        )
    return delta_rows, summary_rows


# ---------- Query feature extraction & bucket analysis (T07-02) ----------

_DIGIT_RE = re.compile(r"\d")


def _len_bucket(token_len: int) -> str:
    if token_len <= 2:
        return "short(1-2)"
    if token_len <= 4:
        return "medium(3-4)"
    return "long(5+)"


def _difficulty_bucket(score: float) -> str:
    if score < 0.5:
        return "hard(<0.5)"
    if score < 0.8:
        return "medium(0.5-0.8)"
    return "easy(>=0.8)"


def extract_query_features(
    queries: Sequence[Mapping[str, str]],
    baseline_scores: Mapping[str, float],
    *,
    output_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Extract per-query features using `api.analyze()` for token length."""
    rows: list[dict[str, Any]] = []
    for row in sorted(queries, key=lambda r: str(r["qid"])):
        qid = str(row["qid"])
        query = str(row["query"])
        tokens = api.analyze(query)
        token_len = len(tokens)
        base_ndcg = float(baseline_scores.get(qid, 0.0))
        qclass = str(row.get("query_class", "") or "").strip() or "(missing)"
        rows.append(
            {
                "qid": qid,
                "query": query,
                "token_len": token_len,
                "len_bucket": _len_bucket(token_len),
                "has_digit": bool(_DIGIT_RE.search(query)),
                "baseline_ndcg10": round(base_ndcg, 6),
                "difficulty_bucket": _difficulty_bucket(base_ndcg),
                "query_class": qclass,
            }
        )
    if output_path is not None:
        write_csv(output_path, rows)
    return rows


def bucket_delta_analysis(
    delta_rows: Sequence[Mapping[str, Any]],
    features: Sequence[Mapping[str, Any]],
    *,
    feature_cols: Sequence[str] = ("len_bucket", "has_digit", "difficulty_bucket", "query_class"),
    min_group_size: int = 20,
    seed: int = 42,
    n_resamples: int = 1000,
) -> list[dict[str, Any]]:
    """Aggregate per-query delta by feature buckets with bootstrap 95% CI."""
    feat_by_qid = {str(r["qid"]): r for r in features}
    by_run: dict[str, dict[str, float]] = {}
    for row in delta_rows:
        by_run.setdefault(str(row["run_name"]), {})[str(row["qid"])] = float(row["delta"])

    out: list[dict[str, Any]] = []
    for run_name in sorted(by_run):
        scores_by_qid = by_run[run_name]
        for col in feature_cols:
            groups: dict[str, dict[str, float]] = {}
            for qid, delta in scores_by_qid.items():
                feat = feat_by_qid.get(qid)
                if feat is None:
                    continue
                bucket = str(feat.get(col, "(missing)"))
                groups.setdefault(bucket, {})[qid] = delta
            for bucket in sorted(groups):
                grp = groups[bucket]
                mean_d, ci_low, ci_high = eval_mod.bootstrap_ci(
                    grp, n_resamples=n_resamples, ci=0.95, seed=seed
                )
                n = len(grp)
                out.append(
                    {
                        "run_name": run_name,
                        "feature": col,
                        "bucket": bucket,
                        "n": n,
                        "mean_delta": round(mean_d, 6),
                        "ci_low": round(ci_low, 6),
                        "ci_high": round(ci_high, 6),
                        "small_sample_warning": n < min_group_size,
                    }
                )
    return out


# ---------- Case study generator (T07-03) ----------

def _load_expansions_by_qid(path: Path | str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("qid") is not None:
                out[str(rec["qid"])] = rec
    return out


def _format_top_docs(
    ranked: Sequence[tuple[str, float]],
    judged: Mapping[str, int],
    *,
    top_k: int = 5,
) -> list[str]:
    lines: list[str] = []
    for rank, (docid, score) in enumerate(ranked[:top_k], start=1):
        label = str(judged[docid]) if docid in judged else "unjudged"
        lines.append(f"  {rank}. `{docid}` ({score:.4f}) — grade: `{label}`")
    return lines or ["  (no results)"]


def generate_case_studies_md(
    delta_rows: Sequence[Mapping[str, Any]],
    baseline_results: Mapping[str, Sequence[tuple[str, float]]],
    method_results: Mapping[str, Sequence[tuple[str, float]]],
    qrels: Mapping[str, Mapping[str, int]],
    expansions: Mapping[str, Mapping[str, Any]],
    *,
    method_name: str,
    baseline_name: str = "bm25",
    top_k: int = 5,
    top_terms: int = 10,
    output_path: Path | str | None = None,
) -> str:
    """Generate a report-ready Markdown summary of top-k wins and top-k losses."""
    rows = [r for r in delta_rows if str(r["run_name"]) == method_name]
    if not rows:
        rows = list(delta_rows)
    wins = sorted(rows, key=lambda r: (-float(r["delta"]), str(r["qid"])))[:top_k]
    losses = sorted(rows, key=lambda r: (float(r["delta"]), str(r["qid"])))[:top_k]

    def _section(title: str, items: Sequence[Mapping[str, Any]]) -> list[str]:
        out = [f"## {title}", ""]
        for row in items:
            qid = str(row["qid"])
            rec = expansions.get(qid, {})
            query = str(rec.get("query", row.get("query", "")))
            exp_dict = rec.get("expansion", {}) or {}
            terms_sorted = sorted(exp_dict.items(), key=lambda x: (-float(x[1]), x[0]))[:top_terms]
            terms_str = ", ".join(f"`{t}` ({float(w):.3f})" for t, w in terms_sorted) or "(empty)"
            judged = qrels.get(qid, {})
            out.append(
                f"### qid `{qid}`: `{query}` "
                f"({baseline_name}: {float(row['baseline_score']):.4f} → "
                f"{method_name}: {float(row['method_score']):.4f}, "
                f"Δ = {float(row['delta']):+.4f})"
            )
            out.append(f"- **Top expansion terms**: {terms_str}")
            out.append(f"- **{baseline_name} top-5**:")
            out.extend(_format_top_docs(baseline_results.get(qid, ()), judged, top_k=5))
            out.append(f"- **{method_name} top-5**:")
            out.extend(_format_top_docs(method_results.get(qid, ()), judged, top_k=5))
            out.append("")
        return out

    lines = [
        f"# Case Studies: {method_name} vs {baseline_name}",
        "",
        *_section(f"Top-{len(wins)} Wins", wins),
        *_section(f"Top-{len(losses)} Losses", losses),
    ]
    md = "\n".join(lines).rstrip() + "\n"
    if output_path is not None:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(md, encoding="utf-8")
    return md


# ---------- Bonus analyses: hit rate (T07-05), oracle (T07-06), selective QE (T07-07) ----------

def expansion_term_hit_rate(
    engine: Any,
    expansions: Mapping[str, Mapping[str, Any]],
    results: Mapping[str, Sequence[tuple[str, float]]],
    qrels: Mapping[str, Mapping[str, int]],
    *,
    top_k: int = 10,
    binary_threshold: int = 1,
) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Measure expansion-term hit rate in relevant vs non-relevant top-k docs (T07-05)."""
    per_query_rows: list[dict[str, Any]] = []
    rel_rates: list[float] = []
    nonrel_rates: list[float] = []

    for qid in sorted(expansions, key=str):
        rec = expansions[qid]
        exp_terms = set(rec.get("expansion", {}) or {})
        if not exp_terms:
            continue
        judged = qrels.get(qid, {})
        top_docs = [d for d, _ in results.get(qid, ())[:top_k]]
        q_rel: list[float] = []
        q_nonrel: list[float] = []
        for docid in top_docs:
            if docid not in judged:
                continue
            doc_terms = set(engine.doc_vector(docid, "contents"))
            rate = len(exp_terms & doc_terms) / len(exp_terms)
            if judged[docid] >= binary_threshold:
                q_rel.append(rate)
            else:
                q_nonrel.append(rate)
        r_avg = sum(q_rel) / len(q_rel) if q_rel else None
        nr_avg = sum(q_nonrel) / len(q_nonrel) if q_nonrel else None
        if r_avg is not None:
            rel_rates.append(r_avg)
        if nr_avg is not None:
            nonrel_rates.append(nr_avg)
        per_query_rows.append(
            {
                "qid": qid,
                "num_exp_terms": len(exp_terms),
                "n_rel_top_k": len(q_rel),
                "n_nonrel_top_k": len(q_nonrel),
                "rel_hit_rate": round(r_avg, 6) if r_avg is not None else "",
                "nonrel_hit_rate": round(nr_avg, 6) if nr_avg is not None else "",
            }
        )

    summary = {
        "n_queries": len(per_query_rows),
        "mean_rel_hit_rate": round(sum(rel_rates) / len(rel_rates), 6) if rel_rates else 0.0,
        "mean_nonrel_hit_rate": round(sum(nonrel_rates) / len(nonrel_rates), 6) if nonrel_rates else 0.0,
    }
    return per_query_rows, summary


def compute_oracle_upper_bound(
    per_query: PerQueryMap,
    run_names: Sequence[str],
    *,
    metric: str = "ndcg@10",
) -> tuple[dict[str, float], dict[str, Any]]:
    """Compute per-query oracle upper bound picking the best run per query (T07-06).

    Note: Uses qrels labels strictly as an upper-bound reference, not a runnable method.
    """
    if not run_names:
        raise ValueError("run_names must not be empty")
    qids = sorted({q for r in run_names for q in per_query.get(r, {}).get(metric, {})}, key=str)
    oracle_scores: dict[str, float] = {}
    win_source: dict[str, int] = {r: 0 for r in run_names}
    for qid in qids:
        best_run = max(run_names, key=lambda r: per_query.get(r, {}).get(metric, {}).get(qid, 0.0))
        oracle_scores[qid] = float(per_query.get(best_run, {}).get(metric, {}).get(qid, 0.0))
        win_source[best_run] += 1
    mean_oracle = sum(oracle_scores.values()) / len(oracle_scores) if oracle_scores else 0.0
    summary: dict[str, Any] = {
        "metric": metric,
        "n": len(qids),
        "oracle_mean": round(mean_oracle, 6),
        "uses_labels_upper_bound_only": True,
        "best_source_counts": win_source,
    }
    return oracle_scores, summary


def select_and_merge_runs(
    baseline_results: Mapping[str, Sequence[tuple[str, float]]],
    qe_results: Mapping[str, Sequence[tuple[str, float]]],
    features: Sequence[Mapping[str, Any]],
    *,
    max_token_len: int = 2,
    skip_with_digit: bool = False,
    output_run_path: Path | str | None = None,
    run_name: str = "wands__bm25__selective__len2",
    depth: int = 1000,
) -> tuple[dict[str, list[tuple[str, float]]], dict[str, int]]:
    """Rule-based selective QE selecting from existing runs without re-retrieval (T07-07)."""
    from qe_ir.experiments import runs as runs_mod

    feat_by_qid = {str(r["qid"]): r for r in features}
    all_qids = sorted(set(baseline_results) | set(qe_results), key=str)
    merged: dict[str, list[tuple[str, float]]] = {}
    counts = {"used_qe": 0, "used_baseline": 0}
    for qid in all_qids:
        feat = feat_by_qid.get(qid, {})
        token_len = int(feat.get("token_len", 0))
        has_digit = bool(feat.get("has_digit", False))
        use_qe = token_len <= max_token_len and (not skip_with_digit or not has_digit)
        chosen = qe_results.get(qid, ()) if use_qe else baseline_results.get(qid, ())
        merged[qid] = list(chosen)
        counts["used_qe" if use_qe else "used_baseline"] += 1
    if output_run_path is not None:
        runs_mod.write_run(output_run_path, merged, run_name, depth=depth)
    return merged, counts


def sweep_selective_thresholds(
    per_query: PerQueryMap,
    baseline_run: str,
    qe_run: str,
    features: Sequence[Mapping[str, Any]],
    thresholds: Sequence[int] = (1, 2, 3, 4, 5),
    *,
    metric: str = "ndcg@10",
    skip_with_digit: bool = False,
) -> list[dict[str, Any]]:
    """Sweep `max_token_len` thresholds for selective QE on per-query scores (T07-07)."""
    base_s = per_query[baseline_run].get(metric, {})
    qe_s = per_query[qe_run].get(metric, {})
    feat_by_qid = {str(r["qid"]): r for r in features}
    qids = sorted(set(base_s) | set(qe_s), key=str)
    out: list[dict[str, Any]] = []
    for thr in thresholds:
        vals: list[float] = []
        used_qe = 0
        for qid in qids:
            feat = feat_by_qid.get(qid, {})
            tlen = int(feat.get("token_len", 0))
            has_d = bool(feat.get("has_digit", False))
            use_qe = tlen <= thr and (not skip_with_digit or not has_d)
            if use_qe:
                used_qe += 1
                vals.append(float(qe_s.get(qid, 0.0)))
            else:
                vals.append(float(base_s.get(qid, 0.0)))
        out.append(
            {
                "max_token_len": thr,
                "skip_with_digit": skip_with_digit,
                "used_qe": used_qe,
                "used_baseline": len(qids) - used_qe,
                "mean_score": round(sum(vals) / len(vals), 6) if vals else 0.0,
            }
        )
    return out


# ---------- `analysis` CLI (T07-04) ----------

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


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--per-query", default=None, help="Path to per_query.csv")
    parser.add_argument("--queries", default=None, help="Path to queries.tsv")
    parser.add_argument("--baseline", default="wands__bm25__none__base")
    parser.add_argument("--methods", nargs="*", default=None)
    parser.add_argument("--metric", default="ndcg@10")
    parser.add_argument("--epsilon", type=float, default=None)
    parser.add_argument("--eval-dir", default=None)
    parser.add_argument("--min-group-size", type=int, default=20)


def run(args: argparse.Namespace) -> int:
    cfg = cfg_mod.get_config()
    settings = eval_mod.eval_settings(cfg)
    eval_dir = Path(args.eval_dir) if args.eval_dir else Path(settings["eval_dir"])
    pq_path = Path(args.per_query) if args.per_query else eval_dir / "per_query.csv"
    queries_path = Path(args.queries) if args.queries else cfg.path("data", "processed_dir") / "queries.tsv"
    if not pq_path.is_file():
        print(f"error: per_query.csv not found: {pq_path}", file=sys.stderr)
        return 1

    pq = load_per_query_csv(pq_path)
    delta_rows, summary_rows = compute_deltas(
        pq,
        args.baseline,
        args.methods,
        metric=args.metric,
        epsilon=args.epsilon,
        cfg=cfg,
    )
    write_csv(eval_dir / "delta_by_query.csv", delta_rows)
    write_csv(eval_dir / "win_loss_tie.csv", summary_rows)

    if queries_path.is_file():
        queries = _load_queries_tsv(queries_path)
        base_scores = pq[args.baseline].get(args.metric, {})
        feats = extract_query_features(queries, base_scores, output_path=eval_dir / "query_features.csv")
        buckets = bucket_delta_analysis(
            delta_rows,
            feats,
            min_group_size=args.min_group_size,
            seed=int(cfg.get("output", "seed", 42)),
        )
        write_csv(eval_dir / "bucket_analysis.csv", buckets)

    all_runs = [args.baseline, *(r["run_name"] for r in summary_rows)]
    _, oracle_summary = compute_oracle_upper_bound(pq, all_runs, metric=args.metric)
    (eval_dir / "oracle_summary.json").write_text(
        json.dumps(oracle_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote analysis outputs under {eval_dir}")
    return 0
