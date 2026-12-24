"""Unit tests for `qe_ir.evaluation.analysis` (T07-01~T07-07)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.evaluation.analysis import (
    bucket_delta_analysis,
    classify_delta,
    compute_deltas,
    compute_oracle_upper_bound,
    expansion_term_hit_rate,
    extract_query_features,
    generate_case_studies_md,
    select_and_merge_runs,
    sweep_selective_thresholds,
)
from qe_ir.core.testing import load_expansions, load_qrels, load_queries, reference_engine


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


class CaseStudyTest(unittest.TestCase):
    def test_generate_case_studies_markdown(self) -> None:
        exps = {str(r["qid"]): r for r in load_expansions("llm")}
        qrels = load_qrels()
        deltas = [
            {"run_name": "m1", "qid": "0", "baseline_score": 0.4, "method_score": 0.9, "delta": 0.5},
            {"run_name": "m1", "qid": "3", "baseline_score": 0.8, "method_score": 0.5, "delta": -0.3},
        ]
        base_res = {"0": [("3", 3.0)], "3": [("25", 2.0)]}
        meth_res = {"0": [("3", 4.0), ("999", 1.0)], "3": [("25", 1.5)]}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "case_studies.md"
            md = generate_case_studies_md(
                deltas,
                base_res,
                meth_res,
                qrels,
                exps,
                method_name="m1",
                baseline_name="bm25",
                top_k=1,
                output_path=out,
            )
            self.assertTrue(out.is_file())
            self.assertIn("Top-1 Wins", md)
            self.assertIn("Top-1 Losses", md)
            self.assertIn("red sofa", md)
            self.assertIn("unjudged", md)


class BonusAnalysesTest(unittest.TestCase):
    def test_expansion_term_hit_rate(self) -> None:
        engine = reference_engine()
        exps = {str(r["qid"]): r for r in load_expansions("llm")}
        qrels = load_qrels()
        results = {q["qid"]: engine.search_text(q["query"], "bm25", k=10) for q in load_queries()}
        rows, summary = expansion_term_hit_rate(engine, exps, results, qrels, top_k=10)
        self.assertEqual(len(rows), len(exps))
        self.assertIn("mean_rel_hit_rate", summary)
        self.assertIn("mean_nonrel_hit_rate", summary)
        self.assertTrue(0.0 <= summary["mean_rel_hit_rate"] <= 1.0)

    def test_oracle_upper_bound(self) -> None:
        pq = {
            "base": {"ndcg@10": {"0": 0.4, "1": 0.8}},
            "m1": {"ndcg@10": {"0": 0.7, "1": 0.5}},
        }
        scores, summary = compute_oracle_upper_bound(pq, ["base", "m1"])
        self.assertEqual(scores, {"0": 0.7, "1": 0.8})
        self.assertAlmostEqual(summary["oracle_mean"], 0.75)
        self.assertTrue(summary["uses_labels_upper_bound_only"])

    def test_selective_run_and_threshold_sweep(self) -> None:
        from qe_ir.experiments import runs

        feats = [
            {"qid": "0", "token_len": 2, "has_digit": False},
            {"qid": "1", "token_len": 5, "has_digit": False},
        ]
        base_r = {"0": [("a", 1.0)], "1": [("b", 2.0)]}
        qe_r = {"0": [("c", 3.0)], "1": [("d", 4.0)]}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fixture__bm25__selective__len2.trec"
            merged, counts = select_and_merge_runs(
                base_r,
                qe_r,
                feats,
                max_token_len=2,
                output_run_path=out,
                run_name="fixture__bm25__selective__len2",
            )
            self.assertEqual(counts, {"used_qe": 1, "used_baseline": 1})
            self.assertEqual(merged["0"], [("c", 3.0)])
            self.assertEqual(merged["1"], [("b", 2.0)])
            self.assertEqual(runs.validate_run(out), [])

        pq = {
            "base": {"ndcg@10": {"0": 0.4, "1": 0.8}},
            "qe": {"ndcg@10": {"0": 0.7, "1": 0.5}},
        }
        sweep = sweep_selective_thresholds(pq, "base", "qe", feats, thresholds=(1, 2, 5))
        self.assertEqual([r["mean_score"] for r in sweep], [0.6, 0.75, 0.6])


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
