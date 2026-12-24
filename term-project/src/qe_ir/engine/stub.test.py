"""`qe_ir/engine/stub.py` 測試：極小手算案例（T00-02）+ CONTRACTS §5 介面契約測試（T00-03）。"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api

from qe_ir.engine import stub
from qe_ir.core.testing import TOL, EngineContract, fixture_path, reference_engine, test_config


def _hand_engine() -> stub.StubEngine:
    cfg = test_config()
    return stub.StubEngine.from_jsonl(
        fixture_path("hand", "corpus.jsonl"),
        k1=cfg.get("rank", "k1"), b=cfg.get("rank", "b"),
        field_weights=cfg.get("rank", "field_weights"),
        analyzer=str.split,  # 手算案例的文字已斷好詞，以空白斷詞，不受 analyze() 版本影響
    )


class HandCaseTest(unittest.TestCase):
    """fixtures/hand/cases.json：stub 的四個 model 與手算值吻合（誤差 ≤ 1e-6）。"""

    def test_hand_cases(self) -> None:
        cases = json.loads(fixture_path("hand", "cases.json").read_text(encoding="utf-8"))["cases"]
        self.assertEqual({c["model"] for c in cases}, set(api.MODELS))
        engine = _hand_engine()
        for case in cases:
            with self.subTest(case=case["id"], model=case["model"]):
                results = dict(engine.search(case["query"], case["model"]))
                self.assertAlmostEqual(results[case["docid"]], case["expected"], delta=TOL)
                # 文件 h2 不含 red，不應出現在結果中
                self.assertEqual(set(results), {case["docid"]})

    def test_hand_case_intermediates(self) -> None:
        """README 手算過程中的中間值：idf、平均長度、文件長度。"""
        e = _hand_engine()
        self.assertAlmostEqual(e._idf_bm25("red"), 0.6931471805599453, delta=1e-12)  # ln 2
        self.assertAlmostEqual(e._idf_vsm("red"), 0.3010299956639812, delta=1e-12)   # log10 2
        self.assertEqual(e._idf_vsm("furniture"), 0.0)                               # df = N
        self.assertEqual(e._avglen("contents"), 6.5)
        self.assertEqual((e._avglen("name"), e._avglen("features"), e._avglen("description")), (2, 1, 1.5))
        self.assertEqual(e._len("h1", "contents"), 6)


class StubSpecificTest(unittest.TestCase):
    def test_simple_analyzer(self) -> None:
        self.assertEqual(stub.analyze("Décor & Pillows / A/V Component"),
                         ["décor", "pillows", "a", "v", "component"])
        self.assertEqual(stub.analyze("walnut tv stand 65 '' snake_case"), ["walnut", "tv", "stand", "65", "snake", "case"])
        self.assertTrue(stub.analyzer_ver().startswith("stub-"))

    def test_engine_uses_api_analyze(self) -> None:
        # T02-01 起 api.analyze 為正式版（qe_ir.engine.analyze）；stub 引擎預設跟著它斷詞，不再用簡易版
        e = reference_engine()
        self.assertEqual(e.analyzer_ver, api.analyzer_ver())
        self.assertNotEqual(e.analyzer_ver, stub.analyzer_ver())
        self.assertEqual(e.doc_vector("3", "name"), {t: api.analyze(e.docs["3"]["name"]).count(t)
                                                     for t in api.analyze(e.docs["3"]["name"])})

    def test_duplicate_docid_rejected(self) -> None:
        doc = {"id": "1", **{f: "x" for f in api.ALL_FIELDS}}
        with self.assertRaises(ValueError):
            stub.StubEngine([doc, doc], 1.2, 0.75, {f: 1 for f in api.FIELDS})

    def test_missing_field_weight_rejected(self) -> None:
        with self.assertRaises(ValueError):
            stub.StubEngine([], 1.2, 0.75, {"name": 3})

    def test_bm25f_length_normalization_matters(self) -> None:
        # doc 25（極短）與 doc 3（較長、欄位分布不同）在 bm25 與 bm25f 下的名次不同
        e = reference_engine()
        top_bm25 = e.search_text("red sofa", "bm25", k=1)[0][0]
        top_f = {e.search_text("red sofa", m, k=1)[0][0] for m in ("bm25f_a", "bm25f_b")}
        self.assertEqual(top_bm25, "25")
        self.assertEqual(top_f, {"3"})


class StubContractTest(EngineContract, unittest.TestCase):
    """stub 本身也要通過契約測試（與自己比對 = 檢查測試本身與 stub 的一致性）。"""

    def make_engine(self):
        return reference_engine()


if __name__ == "__main__":
    unittest.main()
