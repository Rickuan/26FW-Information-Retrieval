"""Analysis figures generator and `figures` CLI (T07-01, T07-04).

Uses matplotlib's non-interactive `Agg` backend so charts render cleanly in CI
and headless environments. Outputs PNG files to `output/eval/figures/`.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from qe_ir.core import config as cfg_mod
from qe_ir.evaluation import evaluate as eval_mod

HELP = "Generate analysis figures (win/loss/tie bar, scatter, bucket delta)"


def _read_csv_rows(path: Path | str) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def plot_win_loss_tie_bar(
    summary_rows: Sequence[Mapping[str, Any]],
    output_path: Path | str,
) -> Path:
    """Plot stacked win/tie/loss counts per QE method with `n` and `ε` annotations."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    labels = [str(r["run_name"]).replace("wands__bm25__", "") for r in summary_rows]
    wins = [int(r["wins"]) for r in summary_rows]
    ties = [int(r["ties"]) for r in summary_rows]
    losses = [int(r["losses"]) for r in summary_rows]
    n_val = int(summary_rows[0]["n"]) if summary_rows else 0
    eps_val = float(summary_rows[0]["epsilon"]) if summary_rows else 0.01

    fig, ax = plt.subplots(figsize=(8, 4.5))
    x = list(range(len(labels)))
    ax.bar(x, wins, label="Win", color="#2e8b57")
    ax.bar(x, ties, bottom=wins, label="Tie", color="#b0b0b0")
    bottom_loss = [w + t for w, t in zip(wins, ties)]
    ax.bar(x, losses, bottom=bottom_loss, label="Loss", color="#c94c4c")

    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=15, ha="right")
    ax.set_ylabel("Number of queries")
    ax.set_title(f"Win / Tie / Loss vs Baseline (n={n_val}, ε={eps_val})")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def plot_baseline_vs_method_scatter(
    delta_rows: Sequence[Mapping[str, Any]],
    output_path: Path | str,
    *,
    method_name: str | None = None,
    baseline_name: str = "BM25",
    epsilon: float = 0.01,
) -> Path:
    """Plot baseline vs method per-query scores with `y=x`, `n`, and `ε` annotations."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    rows = [r for r in delta_rows if method_name is None or str(r["run_name"]) == method_name]
    base_scores = [float(r["baseline_score"]) for r in rows]
    meth_scores = [float(r["method_score"]) for r in rows]
    colors = [
        "#2e8b57" if str(r.get("outcome")) == "win" else ("#c94c4c" if str(r.get("outcome")) == "loss" else "#888888")
        for r in rows
    ]
    n_val = len(rows)

    fig, ax = plt.subplots(figsize=(5.5, 5.5))
    ax.scatter(base_scores, meth_scores, c=colors, alpha=0.6, s=24)
    ax.plot([0, 1], [0, 1], linestyle="--", color="#333333", linewidth=1)
    ax.set_xlim(-0.02, 1.02)
    ax.set_ylim(-0.02, 1.02)
    ax.set_xlabel(f"{baseline_name} nDCG@10")
    ax.set_ylabel(f"{method_name or 'Method'} nDCG@10")
    ax.set_title(f"{baseline_name} vs {method_name or 'Method'} (n={n_val}, ε={epsilon})")
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def plot_delta_by_bucket(
    bucket_rows: Sequence[Mapping[str, Any]],
    output_path: Path | str,
    *,
    feature: str = "len_bucket",
) -> Path:
    """Plot mean delta with 95% bootstrap CI error bars across feature buckets."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    filtered = [r for r in bucket_rows if str(r["feature"]) == feature]
    runs = sorted({str(r["run_name"]) for r in filtered})
    buckets = sorted({str(r["bucket"]) for r in filtered})
    lookup = {(str(r["run_name"]), str(r["bucket"])): r for r in filtered}

    fig, ax = plt.subplots(figsize=(8, 4.5))
    width = 0.8 / max(1, len(runs))
    for i, run_name in enumerate(runs):
        xs = [j + (i - (len(runs) - 1) / 2.0) * width for j in range(len(buckets))]
        means = [float(lookup[(run_name, b)]["mean_delta"]) if (run_name, b) in lookup else 0.0 for b in buckets]
        err_low = [
            max(0.0, means[j] - float(lookup[(run_name, b)]["ci_low"])) if (run_name, b) in lookup else 0.0
            for j, b in enumerate(buckets)
        ]
        err_high = [
            max(0.0, float(lookup[(run_name, b)]["ci_high"]) - means[j]) if (run_name, b) in lookup else 0.0
            for j, b in enumerate(buckets)
        ]
        label = run_name.replace("wands__bm25__", "")
        ax.bar(xs, means, width=width, yerr=[err_low, err_high], capsize=3, label=label)

    ax.axhline(0.0, color="#333333", linewidth=0.9)
    ax.set_xticks(range(len(buckets)))
    ax.set_xticklabels(buckets)
    ax.set_ylabel("Mean Δ nDCG@10 (95% CI)")
    ax.set_title(f"Mean Δ nDCG@10 by {feature}")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--eval-dir", default=None)
    parser.add_argument("--out-dir", default=None)


def run(args: argparse.Namespace) -> int:
    cfg = cfg_mod.get_config()
    settings = eval_mod.eval_settings(cfg)
    eval_dir = Path(args.eval_dir) if args.eval_dir else Path(settings["eval_dir"])
    out_dir = Path(args.out_dir) if args.out_dir else eval_dir / "figures"
    eps = float(settings["win_tie_epsilon"])

    wlt_path = eval_dir / "win_loss_tie.csv"
    delta_path = eval_dir / "delta_by_query.csv"
    bucket_path = eval_dir / "bucket_analysis.csv"
    if not wlt_path.is_file() or not delta_path.is_file():
        print("error: run `analysis` first to generate win_loss_tie.csv and delta_by_query.csv", file=sys.stderr)
        return 1

    wlt_rows = _read_csv_rows(wlt_path)
    delta_rows = _read_csv_rows(delta_path)
    plot_win_loss_tie_bar(wlt_rows, out_dir / "win_loss_tie_bar.png")
    for r in wlt_rows:
        rn = r["run_name"]
        plot_baseline_vs_method_scatter(
            delta_rows,
            out_dir / f"scatter_{rn}.png",
            method_name=rn,
            epsilon=float(r.get("epsilon", eps)),
        )
    if bucket_path.is_file():
        bucket_rows = _read_csv_rows(bucket_path)
        for feat in ("len_bucket", "difficulty_bucket"):
            plot_delta_by_bucket(bucket_rows, out_dir / f"delta_by_{feat}.png", feature=feat)

    print(f"wrote figures under {out_dir}")
    return 0
