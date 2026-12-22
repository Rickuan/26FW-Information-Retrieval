"""Error analysis, feature slicing, case studies, and selective QE (T07-01~T07-07).

Reads evaluation outputs (`per_query.csv`), processed queries/qrels, expansion
JSONLs, and TREC run files. Text tokenization uses `api.analyze()` exclusively.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from qe_ir import api
from qe_ir import config as cfg_mod
from qe_ir import evaluate as eval_mod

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
