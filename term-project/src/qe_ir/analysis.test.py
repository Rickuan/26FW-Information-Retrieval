"""Unit tests for `qe_ir.analysis` (T07-01~T07-07)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir.analysis import (
    bucket_delta_analysis,
    classify_delta,
    compute_deltas,
    extract_query_features,
)
from qe_ir.testing import load_queries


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


class QueryFeatureAndBucketTest(unittest.TestCase):
    def test_extract_features_and_bucket_warning(self) -> None:
        queries = load_queries()
        base = {q["qid"]: 0.4 + 0.15 * i for i, q in enumerate(queries)}
        with tempfile.TemporaryDirectory() as tmp:
            out_csv = Path(tmp) / "query_features.csv"
            feats = extract_query_features(queries, base, output_path=out_csv)
            self.assertTrue(out_csv.is_file())
            self.assertEqual(len(feats), len(queries))
            self.assertTrue(all("token_len" in r and "len_bucket" in r for r in feats))

        pq = {
            "base": {"ndcg@10": base},
            "m1": {"ndcg@10": {q["qid"]: min(1.0, base[q["qid"]] + 0.1) for q in queries}},
        }
        deltas, _ = compute_deltas(pq, "base", ["m1"], epsilon=0.01)
        buckets = bucket_delta_analysis(deltas, feats, min_group_size=20, n_resamples=200)
        self.assertGreater(len(buckets), 0)
        # Fixture only has 4 queries so every bucket triggers small_sample_warning
        self.assertTrue(all(r["small_sample_warning"] for r in buckets))
        len_rows = [r for r in buckets if r["feature"] == "len_bucket"]
        self.assertEqual(sum(r["n"] for r in len_rows), len(queries))


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
