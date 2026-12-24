"""Unit tests for `qe_ir.expansion.qe` (T05-04, T05-09..14)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.experiments import runs
from qe_ir.expansion.qe import (
    compose,
    load_expansions_jsonl,
    run_lambda_sensitivity,
    run_llm_ablation,
    run_llm_rm3_stacking,
    run_prf_sensitivity,
    run_qe,
)
from qe_ir.core.testing import fixture_path, load_expansions, load_qrels, load_queries, reference_engine, test_config


class ComposeTest(unittest.TestCase):
    def test_endpoints_and_midpoint(self) -> None:
        orig = {"red": 0.5, "sofa": 0.5}
        exp = {"sofa": 0.25, "couch": 0.75}

        self.assertEqual(compose(orig, exp, 1.0), orig)
        self.assertEqual(compose(orig, exp, 0.0), {"couch": 0.75, "sofa": 0.25})

        mid = compose(orig, exp, 0.5)
        self.assertAlmostEqual(mid["red"], 0.25)
        self.assertAlmostEqual(mid["sofa"], 0.375)
        self.assertAlmostEqual(mid["couch"], 0.375)
        self.assertAlmostEqual(sum(mid.values()), 1.0)

    def test_empty_boundaries(self) -> None:
        orig = {"red": 1.0}
        self.assertEqual(compose(orig, {}, 0.5), orig)
        self.assertEqual(compose({}, orig, 0.5), orig)
        self.assertEqual(compose({}, {}, 0.5), {})

    def test_rejects_invalid_lambda_and_negative_weights(self) -> None:
        with self.assertRaises(ValueError):
            compose({"a": 1.0}, {"b": 1.0}, -0.1)
        with self.assertRaises(ValueError):
            compose({"a": 1.0}, {"b": 1.0}, 1.1)
        with self.assertRaises(ValueError):
            compose({"a": -0.2}, {"b": 1.0}, 0.5)
        with self.assertRaises(ValueError):
            compose({"a": 1.0}, {"b": float("nan")}, 0.5)


class RunnerTest(unittest.TestCase):
    def test_load_expansions_rejects_demo_path_and_stale_analyzer_ver(self) -> None:
        with self.assertRaises(ValueError):
            load_expansions_jsonl("output/cache/llm_demo/foo.jsonl")

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "stale.jsonl"
            bad.write_text(
                json.dumps(
                    {
                        "qid": "0",
                        "query": "red sofa",
                        "method": "llm",
                        "orig": {"red": 0.5, "sofa": 0.5},
                        "expansion": {"couch": 1.0},
                        "raw": "couch",
                        "meta": {"analyzer_ver": "stale-ver"},
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_expansions_jsonl(bad, expected_analyzer_ver="current-ver")

    def test_run_qe_produces_valid_trec_and_meta_on_stub(self) -> None:
        engine = reference_engine()
        exp_path = fixture_path("expansions", "llm__fixture.jsonl")
        with tempfile.TemporaryDirectory() as tmp:
            trec, meta_file = run_qe(
                engine,
                exp_path,
                "fixture__bm25__llm_v1__lam05",
                lam=0.5,
                model="bm25",
                cfg=test_config(),
                runs_dir=tmp,
            )
            self.assertTrue(trec.is_file())
            self.assertTrue(meta_file.is_file())
            self.assertEqual(runs.validate_run(trec), [])
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            self.assertEqual(meta["analyzer_ver"], engine.analyzer_ver)
            self.assertEqual(meta["extra"]["qe"], "llm")
            self.assertEqual(meta["extra"]["lambda"], 0.5)


class _RecordingEngine:
    """Thin wrapper around the stub engine that records composed query dicts passed to `search`."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.analyzer_ver = inner.analyzer_ver
        self.calls: list[dict[str, float]] = []

    def search(self, query_weights, model="bm25", k=1000):
        self.calls.append(dict(query_weights))
        return self._inner.search(query_weights, model, k=k)

    def docids(self):
        return self._inner.docids()

    def doc_vector(self, docid, field="contents"):
        return self._inner.doc_vector(docid, field)

    def collection_stats(self, field="contents"):
        return self._inner.collection_stats(field)


class BonusExperimentsTest(unittest.TestCase):
    _METRIC_KEYS = {"ndcg@10", "recall@100", "map@1000", "judged@10", "delta_ndcg@10"}

    def setUp(self) -> None:
        self.engine = reference_engine()
        self.queries = load_queries()
        self.qrels = load_qrels()
        self.cfg = test_config()
        self.base_ndcg = 0.5

    def _assert_trec_and_meta(self, runs_dir: Path, expected_names: list[str]) -> None:
        for name in expected_names:
            with self.subTest(run_name=name):
                runs.check_run_name(name)
                trec = runs.run_path(runs_dir, name)
                meta_file = runs.meta_path(trec)
                self.assertTrue(trec.is_file(), f"missing {trec}")
                self.assertTrue(meta_file.is_file(), f"missing {meta_file}")
                self.assertEqual(runs.validate_run(trec), [])
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                self.assertEqual(meta["run_name"], name)
                self.assertEqual(meta["analyzer_ver"], self.engine.analyzer_ver)

    def test_run_lambda_sensitivity_reuses_expansions_and_writes_runs(self) -> None:
        method_exps = {
            "rocchio": load_expansions("rocchio"),
            "rm3": load_expansions("rm3"),
            "llm": load_expansions("llm"),
        }
        lambdas = (0.3, 0.5, 0.8)
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch("qe_ir.expansion.qe.RM3Expander.expand_batch", side_effect=AssertionError("must not regenerate RM3")),
            mock.patch("qe_ir.expansion.qe.RocchioExpander.expand_batch", side_effect=AssertionError("must not regenerate Rocchio")),
        ):
            rows = run_lambda_sensitivity(
                self.engine,
                self.queries,
                self.qrels,
                self.base_ndcg,
                method_exps,
                lambdas=lambdas,
                write_runs=True,
                runs_dir=tmp,
                dataset="fixture",
                cfg=self.cfg,
            )
            self.assertEqual(len(rows), len(method_exps) * len(lambdas))
            expected_names = [
                f"fixture__bm25__{method}__lam{lam:g}"
                for method in method_exps
                for lam in lambdas
            ]
            self._assert_trec_and_meta(Path(tmp), expected_names)

        for row in rows:
            self.assertTrue({"method", "lambda", *self._METRIC_KEYS}.issubset(row.keys()))
            self.assertAlmostEqual(row["delta_ndcg@10"], round(row["ndcg@10"] - self.base_ndcg, 6), places=6)

    def test_run_prf_sensitivity_grid_defaults_and_validation(self) -> None:
        for method, expected_lam in (("rm3", 0.5), ("rocchio", 0.6)):
            with self.subTest(method=method), tempfile.TemporaryDirectory() as tmp:
                rows = run_prf_sensitivity(
                    self.engine,
                    self.queries,
                    self.qrels,
                    self.base_ndcg,
                    method,
                    write_runs=True,
                    runs_dir=tmp,
                    dataset="fixture",
                    cfg=self.cfg,
                )
                expected_grid = {(d, t) for d in (5, 10, 20) for t in (10, 20, 30)}
                self.assertEqual(len(rows), 9)
                self.assertEqual({(r["fb_docs"], r["fb_terms"]) for r in rows}, expected_grid)
                for row in rows:
                    self.assertTrue({"fb_docs", "fb_terms", "lambda", *self._METRIC_KEYS}.issubset(row.keys()))
                    self.assertEqual(row["lambda"], expected_lam)
                    self.assertAlmostEqual(row["delta_ndcg@10"], round(row["ndcg@10"] - self.base_ndcg, 6), places=6)

                expected_names = [
                    f"fixture__bm25__{method}__d{d}_t{t}_lam{expected_lam:g}"
                    for d, t in sorted(expected_grid)
                ]
                self._assert_trec_and_meta(Path(tmp), expected_names)

        with self.assertRaises(ValueError):
            run_prf_sensitivity(self.engine, self.queries, self.qrels, self.base_ndcg, "invalid_method")

    def test_run_llm_ablation_variants_missing_raw_and_zero_api(self) -> None:
        llm_exps = [
            {
                "qid": self.queries[0]["qid"],
                "orig": {"red": 0.5, "sofa": 0.5},
                "raw": json.dumps({"keywords": ["velvet", "couch"], "pseudo_doc": "modern living room chair"}),
            },
            # Missing `raw` key and empty `raw` should not crash.
            {"qid": self.queries[1]["qid"], "orig": {"wood": 1.0}},
        ]
        if len(self.queries) > 2:
            llm_exps.append({"qid": self.queries[2]["qid"], "orig": {"lamp": 1.0}, "raw": ""})

        recorder = _RecordingEngine(self.engine)
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch("qe_ir.expansion.qe.OpenAICompatClient.generate", side_effect=AssertionError("no API calls allowed")),
        ):
            rows = run_llm_ablation(
                recorder,
                self.queries[: len(llm_exps)],
                self.qrels,
                self.base_ndcg,
                llm_exps,
                lam=0.5,
                write_runs=True,
                runs_dir=tmp,
                dataset="fixture",
                cfg=self.cfg,
            )
            self.assertEqual([r["variant"] for r in rows], ["keywords_only", "pseudo_doc_only", "both_0.6_0.4"])
            self.assertEqual([r["keywords_weight"] for r in rows], [1.0, 0.0, 0.6])
            for row in rows:
                self.assertTrue({"variant", "keywords_weight", "lambda", *self._METRIC_KEYS}.issubset(row.keys()))
                self.assertAlmostEqual(row["delta_ndcg@10"], round(row["ndcg@10"] - self.base_ndcg, 6), places=6)

            expected_names = [
                "fixture__bm25__llm__keywords_only_lam0.5",
                "fixture__bm25__llm__pseudo_doc_only_lam0.5",
                "fixture__bm25__llm__both_0.6_0.4_lam0.5",
            ]
            self._assert_trec_and_meta(Path(tmp), expected_names)

        # First query of each variant should isolate keywords vs pseudo_doc vs mixture.
        n = len(llm_exps)
        q_kw = recorder.calls[0]
        q_pd = recorder.calls[n]
        q_both = recorder.calls[2 * n]
        self.assertIn("velvet", q_kw)
        self.assertNotIn("chair", q_kw)
        self.assertIn("chair", q_pd)
        self.assertNotIn("velvet", q_pd)
        self.assertIn("velvet", q_both)
        self.assertIn("chair", q_both)

    def test_run_llm_rm3_stacking_weights_normalization_and_empty_boundaries(self) -> None:
        q0 = self.queries[0]["qid"]
        q1 = self.queries[1]["qid"]
        llm_exps = [
            {"qid": q0, "orig": {"red": 1.0}, "expansion": {"couch": 1.0}},
            {"qid": q1, "orig": {"wood": 1.0}, "expansion": {}},
        ]
        rm3_exps = [
            {"qid": q0, "orig": {"red": 1.0}, "expansion": {"sofa": 1.0}},
            {"qid": q1, "orig": {"wood": 1.0}, "expansion": {}},
        ]
        recorder = _RecordingEngine(self.engine)
        with tempfile.TemporaryDirectory() as tmp:
            rows = run_llm_rm3_stacking(
                recorder,
                self.queries[:2],
                self.qrels,
                self.base_ndcg,
                llm_exps,
                rm3_exps,
                w_llm_list=(0.3, 0.5, 0.7),
                lam=0.0,
                write_runs=True,
                runs_dir=tmp,
                dataset="fixture",
                cfg=self.cfg,
            )
            self.assertEqual(len(rows), 3)
            for row in rows:
                self.assertTrue({"w_llm", "w_rm3", "lambda", *self._METRIC_KEYS}.issubset(row.keys()))
                self.assertAlmostEqual(row["w_llm"] + row["w_rm3"], 1.0, places=6)
                self.assertAlmostEqual(row["delta_ndcg@10"], round(row["ndcg@10"] - self.base_ndcg, 6), places=6)

            expected_names = [
                "fixture__bm25__llm_rm3__w0.3_lam0",
                "fixture__bm25__llm_rm3__w0.5_lam0",
                "fixture__bm25__llm_rm3__w0.7_lam0",
            ]
            self._assert_trec_and_meta(Path(tmp), expected_names)

        # Verify normalized mixture at lam=0.0 for w_llm=0.3 (first query call).
        q0_mix = recorder.calls[0]
        self.assertAlmostEqual(q0_mix["couch"], 0.3, places=6)
        self.assertAlmostEqual(q0_mix["sofa"], 0.7, places=6)
        self.assertAlmostEqual(sum(q0_mix.values()), 1.0, places=6)
        # Empty expansion for both sources falls back to orig without collapsing to empty.
        self.assertEqual(recorder.calls[1], {"wood": 1.0})

        with self.assertRaises(ValueError):
            run_llm_rm3_stacking(self.engine, self.queries[:1], self.qrels, self.base_ndcg, llm_exps, rm3_exps, w_llm_list=(1.2,))


if __name__ == "__main__":
    unittest.main()
