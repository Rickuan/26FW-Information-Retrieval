"""Unit tests for `qe_ir.qe` (T05-04)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir import runs
from qe_ir.qe import compose, load_expansions_jsonl, run_qe
from qe_ir.testing import fixture_path, reference_engine, test_config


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


if __name__ == "__main__":
    unittest.main()
