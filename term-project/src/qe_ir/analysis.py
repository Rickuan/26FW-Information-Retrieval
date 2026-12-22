"""Error analysis, feature slicing, case studies, and selective QE (T07-01~T07-07).

Reads evaluation outputs (`per_query.csv`), processed queries/qrels, expansion
JSONLs, and TREC run files. Text tokenization uses `api.analyze()` exclusively.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Mapping, Sequence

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
