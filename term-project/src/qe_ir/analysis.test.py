"""Unit tests for `qe_ir.analysis` (T07-01~T07-07)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir.analysis import classify_delta, compute_deltas


class DeltaAndWinLossTieTest(unittest.TestCase):
    def test_win_loss_tie_counts_and_epsilon_sensitivity(self) -> None:
        pq = {
            "base": {"ndcg@10": {"0": 0.50, "1": 0.60, "2": 0.40, "3": 0.80}},
            "m1": {"ndcg@10": {"0": 0.70, "1": 0.605, "2": 0.30, "3": 0.80}},
        }
        rows, summary = compute_deltas(pq, "base", ["m1"], epsilon=0.01)
        self.assertEqual(len(rows), 4)
        self.assertEqual(summary[0]["n"], 4)
        self.assertEqual(summary[0]["wins"], 1)
        self.assertEqual(summary[0]["losses"], 1)
        self.assertEqual(summary[0]["ties"], 2)
        self.assertAlmostEqual(summary[0]["mean_delta"], (0.20 + 0.005 - 0.10 + 0.0) / 4, places=5)

        # With smaller epsilon, +0.005 becomes a win
        _, summary2 = compute_deltas(pq, "base", ["m1"], epsilon=0.001)
        self.assertEqual(summary2[0]["wins"], 2)
        self.assertEqual(summary2[0]["ties"], 1)

    def test_invalid_epsilon_raises(self) -> None:
        with self.assertRaises(ValueError):
            classify_delta(0.1, -0.01)


if __name__ == "__main__":
    unittest.main()
