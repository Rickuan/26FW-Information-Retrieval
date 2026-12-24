"""Unit tests for `qe_ir.expansion.prf` (T05-05, T05-06)."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api
from qe_ir.expansion.prf import RM3Expander, RocchioExpander
from qe_ir.core.testing import fixture_vocabulary, load_queries, reference_engine


class _TinyStats:
    def __init__(self, num_docs: int, df: dict[str, int]) -> None:
        self.num_docs = num_docs
        self.df = df


class _TinyEngine:
    """Minimal hand-checkable engine stub for exact PRF formula tests."""

    analyzer_ver = "tiny-v1"

    def __init__(self) -> None:
        self._docs = {
            "d1": {"red": 2, "sofa": 1},
            "d2": {"red": 1, "chair": 1},
        }
        self._hits = [("d1", 3.0), ("d2", 1.0)]
        self._stats = _TinyStats(num_docs=2, df={"red": 2, "sofa": 1, "chair": 1})

    def search(self, query, model, k=1000):
        return self._hits[:k]

    def doc_vector(self, docid, field="contents"):
        return self._docs[docid]

    def collection_stats(self, field="contents"):
        return self._stats


class RocchioTest(unittest.TestCase):
    def test_hand_calculated_tfidf_centroid(self) -> None:
        engine = _TinyEngine()
        exp = RocchioExpander(engine, fb_docs=2, fb_terms=10, gamma=0.0)
        orig, dist = exp.expand("red sofa")
        self.assertEqual(orig, {"red": 0.5, "sofa": 0.5})

        idf_red = math.log(1.0 + (2 - 2 + 0.5) / (2 + 0.5))
        idf_sofa = math.log(1.0 + (2 - 1 + 0.5) / (1 + 0.5))
        idf_chair = math.log(1.0 + (2 - 1 + 0.5) / (1 + 0.5))
        raw = {
            "red": 0.5 * (2 + 1) * idf_red,
            "sofa": 0.5 * 1 * idf_sofa,
            "chair": 0.5 * 1 * idf_chair,
        }
        total = sum(raw.values())
        for term, val in raw.items():
            self.assertAlmostEqual(dist[term], val / total, places=5)
        self.assertAlmostEqual(sum(dist.values()), 1.0, places=5)

    def test_negative_feedback_is_clamped_to_zero(self) -> None:
        engine = _TinyEngine()
        exp = RocchioExpander(engine, fb_docs=1, fb_terms=10, gamma=1.0)
        _, dist = exp.expand("red sofa", nonrel_docids=["d2"])
        # chair is only in non-relevant d2 -> clamped out
        self.assertNotIn("chair", dist)
        self.assertGreater(dist.get("sofa", 0.0), 0.0)

    def test_fixture_batch_outputs_contract_jsonl_in_vocab(self) -> None:
        engine = reference_engine()
        vocab = fixture_vocabulary()
        queries = load_queries()
        expander = RocchioExpander(engine, fb_docs=3, fb_terms=6, gamma=0.0)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "rocchio__test.jsonl"
            records = expander.expand_batch(queries, out)
            self.assertEqual(len(records), len(queries))
            lines = out.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), len(queries))
            for line in lines:
                rec = json.loads(line)
                self.assertEqual(rec["method"], "rocchio")
                self.assertIsNone(rec["raw"])
                self.assertEqual(rec["meta"]["analyzer_ver"], api.analyzer_ver())
                self.assertAlmostEqual(sum(rec["orig"].values()), 1.0, places=5)
                self.assertAlmostEqual(sum(rec["expansion"].values()), 1.0, places=5)
                self.assertTrue(set(rec["expansion"]).issubset(vocab))
                self.assertLessEqual(len(rec["expansion"]), 6)


class RM3Test(unittest.TestCase):
    def test_hand_calculated_relevance_model(self) -> None:
        engine = _TinyEngine()
        # d1 score=3.0 -> P(d1|q)=0.75, len=3 (red:2/3, sofa:1/3)
        # d2 score=1.0 -> P(d2|q)=0.25, len=2 (red:1/2, chair:1/2)
        exp = RM3Expander(engine, fb_docs=2, fb_terms=10)
        orig, dist = exp.expand("red sofa")
        self.assertEqual(orig, {"red": 0.5, "sofa": 0.5})
        self.assertAlmostEqual(dist["red"], 0.75 * (2 / 3) + 0.25 * (1 / 2), places=5)
        self.assertAlmostEqual(dist["sofa"], 0.75 * (1 / 3), places=5)
        self.assertAlmostEqual(dist["chair"], 0.25 * (1 / 2), places=5)
        self.assertAlmostEqual(sum(dist.values()), 1.0, places=5)

    def test_fixture_batch_outputs_contract_jsonl_in_vocab(self) -> None:
        engine = reference_engine()
        vocab = fixture_vocabulary()
        queries = load_queries()
        expander = RM3Expander(engine, fb_docs=3, fb_terms=6)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "rm3__test.jsonl"
            records = expander.expand_batch(queries, out)
            self.assertEqual(len(records), len(queries))
            lines = out.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), len(queries))
            for line in lines:
                rec = json.loads(line)
                self.assertEqual(rec["method"], "rm3")
                self.assertIsNone(rec["raw"])
                self.assertEqual(rec["meta"]["analyzer_ver"], api.analyzer_ver())
                self.assertAlmostEqual(sum(rec["orig"].values()), 1.0, places=5)
                self.assertAlmostEqual(sum(rec["expansion"].values()), 1.0, places=5)
                self.assertTrue(set(rec["expansion"]).issubset(vocab))
                self.assertLessEqual(len(rec["expansion"]), 6)


if __name__ == "__main__":
    unittest.main()
