"""`qe_ir/core/api.py` 單元測試：排序規則、輸入檢查、資料型別、open_engine。"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api
from qe_ir.core.testing import fixture_path, test_config


class SortTest(unittest.TestCase):
    def test_score_desc_then_docid_asc(self) -> None:
        items = [("b", 1.0), ("a", 1.0), ("c", 2.0), ("100", 1.0), ("21", 1.0)]
        self.assertEqual([d for d, _ in api.rank(items, 10)], ["c", "100", "21", "a", "b"])

    def test_ties_at_score_precision(self) -> None:
        # 差異小於 SCORE_DECIMALS 位 → 同分，依 docid；回傳保留原始分數
        res = api.rank({"b": 1.0000001, "a": 1.0}, 10)
        self.assertEqual(res, [("a", 1.0), ("b", 1.0000001)])
        res = api.rank({"b": 1.00001, "a": 1.0}, 10)
        self.assertEqual([d for d, _ in res], ["b", "a"])

    def test_truncation(self) -> None:
        self.assertEqual(len(api.rank({str(i): float(i) for i in range(10)}, 3)), 3)


class ValidateTest(unittest.TestCase):
    def test_validate_query(self) -> None:
        self.assertEqual(api.validate_query({"a": 1, "b": 0.0, "c": 0.5}), {"a": 1.0, "c": 0.5})
        for bad in ({"a": -1}, {"a": math.nan}, {"a": math.inf}, {"": 1}, {1: 1}, {"a": "1"}, {"a": True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                api.validate_query(bad)
        with self.assertRaises(TypeError):
            api.validate_query([("a", 1)])

    def test_validate_model_k_field(self) -> None:
        for m in api.MODELS:
            api.validate_model(m)
        with self.assertRaises(ValueError):
            api.validate_model("BM25")
        api.validate_k(1)
        for bad in (0, -5, 2.0, True):
            with self.assertRaises(ValueError):
                api.validate_k(bad)
        api.validate_field("contents")
        with self.assertRaises(ValueError):
            api.validate_field("title")


class TypesTest(unittest.TestCase):
    def test_doc_fields(self) -> None:
        rec = {"id": 7, "name": "Sofa", "class": None, "category": "A / B", "description": "d",
               "contents": "Sofa\nA / B\nd"}
        self.assertEqual(api.doc_fields(rec), {"id": "7", "name": "Sofa", "class": "", "category": "A / B",
                                               "description": "d", "features": ""})

    def test_collection_lm(self) -> None:
        st = api.CollectionStats("contents", 2, {"a": 1, "b": 2}, {"a": 1, "b": 3}, 4, 2.0)
        self.assertEqual((st.lm("a"), st.lm("b"), st.lm("z")), (0.25, 0.75, 0.0))
        empty = api.CollectionStats("x", 0, {}, {}, 0, 0.0)
        self.assertEqual(empty.lm("a"), 0.0)

    def test_explanation_total(self) -> None:
        items = (api.ExplanationItem("a", "name", 1.0, 0.25), api.ExplanationItem("a", "class", 1.0, 0.5))
        self.assertEqual(api.Explanation("1", "bm25f_b", 0.75, items).total(), 0.75)


class OpenEngineTest(unittest.TestCase):
    def test_open_stub_on_fixture(self) -> None:
        engine = api.open_engine("stub", cfg=test_config())
        self.assertEqual(len(engine.docids()), 10)
        self.assertEqual(engine.analyzer_ver, api.analyzer_ver())

    def test_open_with_corpus_path(self) -> None:
        engine = api.open_engine("stub", corpus_path=fixture_path("hand", "corpus.jsonl"), cfg=test_config())
        self.assertEqual(engine.docids(), ["h1", "h2"])

    def test_unknown_kind(self) -> None:
        with self.assertRaises(ValueError):
            api.open_engine("lucene", cfg=test_config())


if __name__ == "__main__":
    unittest.main()
