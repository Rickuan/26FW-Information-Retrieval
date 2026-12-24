"""Unit tests for `qe_ir.evaluation.plots` (T07-01, T07-04)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.evaluation.plots import (
    plot_baseline_vs_method_scatter,
    plot_delta_by_bucket,
    plot_win_loss_tie_bar,
)


class PlotsTest(unittest.TestCase):
    def test_generates_nonempty_pngs(self) -> None:
        summary = [
            {"run_name": "m1", "n": 4, "epsilon": 0.01, "wins": 2, "ties": 1, "losses": 1},
            {"run_name": "m2", "n": 4, "epsilon": 0.01, "wins": 1, "ties": 2, "losses": 1},
        ]
        deltas = [
            {"run_name": "m1", "baseline_score": 0.4, "method_score": 0.7, "outcome": "win"},
            {"run_name": "m1", "baseline_score": 0.6, "method_score": 0.6, "outcome": "tie"},
            {"run_name": "m1", "baseline_score": 0.8, "method_score": 0.5, "outcome": "loss"},
        ]
        buckets = [
            {
                "run_name": "m1",
                "feature": "len_bucket",
                "bucket": "short(1-2)",
                "mean_delta": 0.12,
                "ci_low": 0.05,
                "ci_high": 0.19,
            },
            {
                "run_name": "m1",
                "feature": "len_bucket",
                "bucket": "long(5+)",
                "mean_delta": -0.04,
                "ci_low": -0.10,
                "ci_high": 0.02,
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            p1 = plot_win_loss_tie_bar(summary, Path(tmp) / "wlt.png")
            p2 = plot_baseline_vs_method_scatter(deltas, Path(tmp) / "scatter.png", method_name="m1")
            p3 = plot_delta_by_bucket(buckets, Path(tmp) / "bucket.png", feature="len_bucket")
            for p in (p1, p2, p3):
                self.assertTrue(p.is_file())
                self.assertGreater(p.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
