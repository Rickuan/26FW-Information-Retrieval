"""qe_ir.evaluate 的單元測試（T06-02～T06-06）。"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir import evaluate, runs, testing


class EvaluateCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qrels = testing.load_qrels()
        ref_path = testing.fixture_path("eval", "reference_metrics.json")
        self.ref = json.loads(ref_path.read_text(encoding="utf-8"))

    def test_fixture_runs_match_reference(self) -> None:
        for run_name, expected in self.ref.items():
            run_file = testing.fixture_path("runs", f"{run_name}.trec")
            res = runs.read_run(run_file)
            means, per_q = evaluate.evaluate_run(res, self.qrels, binary_threshold=1, map_depth=1000)
            for metric, exp_val in expected["means"].items():
                self.assertAlmostEqual(means[metric], exp_val, delta=1e-6, msg=f"{run_name} {metric}")
            for metric, exp_map in expected["per_query"].items():
                for qid, exp_v in exp_map.items():
                    self.assertAlmostEqual(per_q[metric][qid], exp_v, delta=1e-6)

    def test_judged_at_k_hand_case(self) -> None:
        qrels = {"q1": {"d1": 2, "d2": 0, "d3": 1}, "q2": {"d4": 1}}
        results = {
            "q1": [("d1", 5.0), ("d99", 4.0), ("d2", 3.0), ("d88", 2.0), ("d3", 1.0)],
            # q2 缺席
        }
        j5 = evaluate.judged_at_k(results, qrels, k=5)
        self.assertAlmostEqual(j5["q1"], 3 / 5)
        self.assertAlmostEqual(j5["q2"], 0.0)
        j2 = evaluate.judged_at_k(results, qrels, k=2)
        self.assertAlmostEqual(j2["q1"], 1 / 2)

    def test_edge_cases_missing_query_and_no_positive_qrels(self) -> None:
        qrels = {
            "q_pos": {"d1": 2, "d2": 1},
            "q_nopos": {"d3": 0},
            "q_absent": {"d4": 2},
        }
        results = {
            "q_pos": [("d_unjudged", 10.0), ("d2", 5.0)],
            "q_nopos": [("d3", 1.0)],
        }
        means, per_q = evaluate.evaluate_run(results, qrels, binary_threshold=1, map_depth=1000)
        self.assertEqual(set(per_q["ndcg@10"].keys()), {"q_pos", "q_nopos", "q_absent"})
        self.assertEqual(per_q["ndcg@10"]["q_nopos"], 0.0)
        self.assertEqual(per_q["ndcg@10"]["q_absent"], 0.0)
        self.assertGreater(per_q["ndcg@10"]["q_pos"], 0.0)
        self.assertAlmostEqual(per_q["judged@10"]["q_pos"], 0.1)
        self.assertAlmostEqual(per_q["judged@10"]["q_nopos"], 0.1)
        self.assertEqual(per_q["judged@10"]["q_absent"], 0.0)
        self.assertAlmostEqual(means["ndcg@10"], per_q["ndcg@10"]["q_pos"] / 3.0, delta=1e-6)

    def test_empty_results_returns_zeros(self) -> None:
        means, per_q = evaluate.evaluate_run({}, self.qrels)
        for m, val in means.items():
            self.assertEqual(val, 0.0, msg=m)
            self.assertEqual(len(per_q[m]), len(self.qrels))

    def test_grade_remap_3_1_0(self) -> None:
        qrels = {"q1": {"d1": 2, "d2": 1}}
        results = {"q1": [("d2", 2.0), ("d1", 1.0)]}
        m_lin, _ = evaluate.evaluate_run(results, qrels)
        m_exp, _ = evaluate.evaluate_run(results, qrels, grade_remap={2: 3, 1: 1, 0: 0})
        self.assertLess(m_exp["ndcg@10"], m_lin["ndcg@10"])

    def test_write_per_query_csv(self) -> None:
        run_file = testing.fixture_path("runs", "fixture__bm25__none__base.trec")
        _, per_q = evaluate.evaluate_run(runs.read_run(run_file), self.qrels)
        with tempfile.TemporaryDirectory() as tmp:
            out = evaluate.write_per_query_csv(
                Path(tmp) / "per_query.csv",
                {"fixture__bm25__none__base": per_q},
            )
            with out.open(encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
        self.assertEqual(rows[0], ["run_name", "qid", "metric", "value"])
        self.assertEqual(len(rows), 1 + 4 * 4)


if __name__ == "__main__":
    unittest.main()
