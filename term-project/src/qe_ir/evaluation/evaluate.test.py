"""qe_ir.evaluation.evaluate 的單元測試（T06-02～T06-06）。"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.evaluation import evaluate

from qe_ir.experiments import runs

from qe_ir.core import testing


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


class SignificanceTests(unittest.TestCase):
    def test_identical_vs_clearly_better_run_ttest_and_fisher(self) -> None:
        qids = [f"q{i}" for i in range(20)]
        base = {q: 0.40 + 0.01 * (i % 5) for i, q in enumerate(qids)}
        same = dict(base)
        better = {q: base[q] + 0.25 + 0.005 * (i % 3) for i, q in enumerate(qids)}

        for method in ("ttest", "fisher"):
            res = evaluate.significance_test(
                base,
                {"same": same, "better": better},
                method=method,
                mtc_method="holm",
                alpha=0.05,
                n_resamples=2000,
                seed=42,
            )
            by_name = {r["run_name"]: r for r in res}
            self.assertAlmostEqual(by_name["same"]["raw_p"], 1.0, places=6)
            self.assertFalse(by_name["same"]["is_sig"])
            self.assertLess(by_name["better"]["raw_p"], 0.01)
            self.assertLess(by_name["better"]["adj_p"], 0.01)
            self.assertTrue(by_name["better"]["is_sig"])

    def test_holm_bonferroni_adjustment_and_none_option(self) -> None:
        adj = evaluate.holm_bonferroni([0.01, 0.04, 0.03])
        self.assertAlmostEqual(adj[0], 0.03)
        self.assertAlmostEqual(adj[2], 0.06)
        self.assertAlmostEqual(adj[1], 0.06)

        base = {f"q{i}": 0.2 for i in range(10)}
        t1 = {f"q{i}": 0.2 + (0.05 if i % 2 == 0 else 0.01) for i in range(10)}
        res_none = evaluate.significance_test(base, {"t1": t1}, mtc_method="none")
        self.assertAlmostEqual(res_none[0]["raw_p"], res_none[0]["adj_p"])


class AggregationAndCliTests(unittest.TestCase):
    def test_evaluate_runs_and_markdown_auto_includes_new_run(self) -> None:
        qrels = testing.load_qrels()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            r1 = testing.fixture_path("runs", "fixture__bm25__none__base.trec")
            r2 = testing.fixture_path("runs", "fixture__bm25__rocchio__lam05.trec")
            (tmp_dir / r1.name).write_text(r1.read_text(encoding="utf-8"), encoding="utf-8")

            means1, pq1 = evaluate.evaluate_runs(sorted(tmp_dir.glob("*.trec")), qrels)
            self.assertEqual(list(means1.keys()), ["fixture__bm25__none__base"])

            # 新增 run 檔後重跑即自動納入表內
            (tmp_dir / r2.name).write_text(r2.read_text(encoding="utf-8"), encoding="utf-8")
            means2, pq2 = evaluate.evaluate_runs(sorted(tmp_dir.glob("*.trec")), qrels)
            self.assertEqual(
                sorted(means2.keys()),
                ["fixture__bm25__none__base", "fixture__bm25__rocchio__lam05"],
            )

            m_csv = evaluate.write_metrics_csv(tmp_dir / "metrics.csv", means2)
            with m_csv.open(encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            self.assertEqual(rows[0], ["run_name", "metric", "value"])
            self.assertEqual(len(rows), 1 + 2 * 4)

            md = evaluate.format_markdown_table(means2, pq2, baseline="fixture__bm25__none__base")
            self.assertIn("fixture__bm25__none__base", md)
            self.assertIn("fixture__bm25__rocchio__lam05", md)
            self.assertIn("| baseline |", md)

    def test_eval_cli_via_main(self) -> None:
        import main as cli_main

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "eval_out"
            rc = cli_main.main(["eval", "--fixture", "--out-dir", str(out_dir)])
            self.assertEqual(rc, 0)
            self.assertTrue((out_dir / "metrics.csv").exists())
            self.assertTrue((out_dir / "per_query.csv").exists())
            self.assertTrue((out_dir / "summary.md").exists())


class BonusEvalTests(unittest.TestCase):
    def test_condensed_list_differs_from_standard_when_unjudged_present(self) -> None:
        qrels = {"q1": {"d1": 2, "d2": 1}, "q2": {"d3": 2}}
        results = {
            # d_unjudged 佔據第 1 名，condensed 移除後 d1 升至第 1 名
            "q1": [("d_unjudged", 10.0), ("d1", 5.0), ("d2", 1.0)],
            "q2": [("d3", 8.0)],
        }
        std_means, _ = evaluate.evaluate_run(results, qrels)
        cond_means, _ = evaluate.evaluate_condensed(results, qrels)
        self.assertNotIn("judged@10", cond_means)
        self.assertGreater(cond_means["ndcg@10"], std_means["ndcg@10"])
        self.assertAlmostEqual(cond_means["ndcg@10"], 1.0, delta=1e-6)

    def test_condensed_list_on_fixture(self) -> None:
        qrels = testing.load_qrels()
        run_file = testing.fixture_path("runs", "fixture__bm25__none__base.trec")
        res = runs.read_run(run_file)
        cond_means, cond_pq = evaluate.evaluate_condensed(res, qrels)
        self.assertEqual(set(cond_means.keys()), {"ndcg@10", "recall@100", "map@1000"})
        self.assertAlmostEqual(cond_means["ndcg@10"], 1.0, delta=1e-6)
        self.assertEqual(len(cond_pq["ndcg@10"]), len(qrels))

    def test_bootstrap_ci_reproducible_and_bounded(self) -> None:
        scores = {f"q{i}": 0.2 + 0.05 * (i % 6) for i in range(30)}
        m1, l1, h1 = evaluate.bootstrap_ci(scores, n_resamples=1000, ci=0.95, seed=42)
        m2, l2, h2 = evaluate.bootstrap_ci(scores, n_resamples=1000, ci=0.95, seed=42)
        self.assertEqual((m1, l1, h1), (m2, l2, h2))
        self.assertLessEqual(l1, m1)
        self.assertLessEqual(m1, h1)


if __name__ == "__main__":
    unittest.main()
