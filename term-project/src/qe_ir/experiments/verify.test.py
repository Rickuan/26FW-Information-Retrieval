"""`qe_ir/experiments/verify.py` 測試（T02-06）。

純 Python 的比對函式一律測試；需要 Pyserini + Java 的案例以 `skipUnless(pyserini_available())` 跳過
（CI 只裝 dev 分組，不裝 verify 分組）。本機：`uv run --group verify python src/qe_ir/experiments/verify.test.py`。
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api
from qe_ir.experiments import verify as vf
from qe_ir.core.testing import fixture_path, load_queries, test_config

HAS_SCIPY = importlib.util.find_spec("scipy") is not None
FIXTURE_CORPUS = fixture_path("processed", "corpus.jsonl")


class MetricTest(unittest.TestCase):
    def test_resort_uses_sort_key(self) -> None:
        self.assertEqual(vf.resort([("b", 1.0), ("a", 1.0000001), ("c", 2.0)]),
                         [("c", 2.0), ("a", 1.0000001), ("b", 1.0)])
        self.assertEqual(vf.resort([("b", 1.0), ("a", 1.0)], k=1), [("a", 1.0)])

    def test_overlap(self) -> None:
        a = [("1", 3.0), ("2", 2.0), ("3", 1.0)]
        b = [("2", 3.0), ("1", 2.0), ("4", 1.0)]
        self.assertEqual(vf.overlap(a, b, 2), 1.0)
        self.assertAlmostEqual(vf.overlap(a, b, 3), 2 / 3)
        self.assertEqual(vf.overlap(a, [], 3), 0.0)
        self.assertIsNone(vf.overlap([], [], 3))
        self.assertEqual(vf.overlap(a[:1], a, 10), 1 / 3)  # 除以較長的一邊

    @unittest.skipUnless(HAS_SCIPY, "需要 scipy（dev 分組，ranx 的依賴）")
    def test_kendall_tau_b_matches_scipy(self) -> None:
        from scipy.stats import kendalltau

        rng = np.random.default_rng(0)
        for _ in range(20):
            n = int(rng.integers(3, 30))
            docs = [str(i) for i in range(n)]
            x = rng.integers(0, 5, n).astype(float)  # 有同分
            y = x + rng.normal(0, 1.5, n).round(0)
            a = [(d, float(s)) for d, s in zip(docs, x)]
            b = [(d, float(s)) for d, s in zip(docs, y)]
            want = kendalltau(x, y, variant="b").statistic
            got = vf.kendall_tau_b(a, b, k=n)
            if np.isnan(want):
                self.assertIsNone(got)
            else:
                self.assertAlmostEqual(got, want, places=12)

    def test_kendall_tau_ties_and_edges(self) -> None:
        a = [("1", 3.0), ("2", 2.0), ("3", 2.0)]
        self.assertEqual(vf.kendall_tau_b(a, a), 1.0)  # 兩邊同樣的同分 → 1
        # a 的 (2, 3) 同分：該對不計，τ-b = (0 − 2) / sqrt((3 − 1)·(3 − 0))
        self.assertAlmostEqual(vf.kendall_tau_b(a, [("1", 1.0), ("2", 2.0), ("3", 3.0)]), -2 / 6 ** 0.5)
        self.assertIsNone(vf.kendall_tau_b(a, [("9", 1.0)]))  # 交集 < 2
        self.assertIsNone(vf.kendall_tau_b([("1", 1.0), ("2", 1.0)], [("1", 2.0), ("2", 1.0)]))  # 一邊全同分

    def test_tie_ratio(self) -> None:
        self.assertEqual(vf.tie_ratio([("1", 2.0), ("2", 1.0), ("3", 1.0), ("4", 0.5)]), 0.5)
        self.assertEqual(vf.tie_ratio([("1", 1.0000001), ("2", 1.0)]), 1.0)  # 6 位小數相同 → 同分
        self.assertIsNone(vf.tie_ratio([]))

    def test_compare_runs_and_flags(self) -> None:
        ours = {"q1": [("a", 2.0), ("b", 1.0)], "q2": [], "q3": [("c", 1.0)]}
        theirs = {"q1": [("b", 2.0), ("a", 1.0)], "q2": [], "q3": [("c", 5.0)]}
        summary, per_query = vf.compare_runs(ours, theirs)
        self.assertEqual(summary["queries"], 3)
        self.assertEqual(summary["top10_overlap_n"], 2)  # q2 兩邊都沒有結果，不列入
        self.assertEqual(summary["top10_overlap_mean"], 1.0)
        self.assertEqual(summary["kendall_tau_mean"], -1.0)  # q1 名次相反；q3 交集只有 1 篇
        self.assertEqual({r["qid"] for r in per_query}, {"q1", "q2", "q3"})
        flags = vf.threshold_flags({**summary, "ndcg10_delta": 0.02}, test_config())
        self.assertEqual(flags, {"pass_top10_overlap": 1.0, "pass_top100_overlap": 1.0,
                                 "pass_kendall_tau": 0.0, "pass_ndcg10_delta": 0.0})

    def test_api_consistency(self) -> None:
        raw = {"q": [("b", 2.2), ("a", 2.2), ("c", 1.1)]}
        self.assertEqual(vf.api_consistency(raw, {"q": [("a", 1.0), ("b", 0.999999), ("c", 0.5)]}), 1.0)
        self.assertEqual(vf.api_consistency(raw, {"q": [("b", 1.0), ("a", 0.999999), ("c", 0.5)]}), 0.0)

    def test_write_compare_csv_replaces_only_its_query_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "verify" / "pyserini_compare.csv"
            vf.write_compare_csv(path, "fixture", {"x": 1.0})
            vf.write_compare_csv(path, "wands", {"x": 0.5, "y": 2.0})
            vf.write_compare_csv(path, "fixture", {"x": 0.25})
            with path.open(encoding="utf-8", newline="") as fh:
                rows = [(r["query_set"], r["metric"], float(r["value"])) for r in csv.DictReader(fh)]
            self.assertEqual(sorted(rows), [("fixture", "x", 0.25), ("wands", "x", 0.5), ("wands", "y", 2.0)])


class SmallFloatTest(unittest.TestCase):
    """Lucene SmallFloat.intToByte4／byte4ToInt 的移植。"""

    def test_known_values(self) -> None:
        for n in range(24):
            self.assertEqual(vf.byte4_to_int(vf.int_to_byte4(n)), n)  # < 24 無損
        self.assertEqual(vf.byte4_to_int(vf.int_to_byte4(100)), 96)
        self.assertEqual(vf.int_to_byte4(2**31 - 1), 255)

    def test_properties(self) -> None:
        prev_b = -1
        for n in range(0, 20000):
            b = vf.int_to_byte4(n)
            d = vf.byte4_to_int(b)
            self.assertTrue(0 <= b <= 255)
            self.assertGreaterEqual(b, prev_b)  # 單調
            self.assertLessEqual(d, n)  # 往下截斷
            self.assertEqual(vf.int_to_byte4(d), b)  # 解碼值是該 byte 的代表值
            prev_b = b

    def test_lucene_doc_len(self) -> None:
        np.testing.assert_array_equal(vf.lucene_doc_len(np.array([0, 5, 100, 23])), [0, 5, 96, 23])


class CollectionTest(unittest.TestCase):
    def test_write_collection_matches_doc_vectors(self) -> None:
        engine = api.open_engine("index", corpus_path=FIXTURE_CORPUS, cfg=test_config())
        with tempfile.TemporaryDirectory() as tmp:
            path = vf.write_collection(engine, Path(tmp))
            docs = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sorted(d["id"] for d in docs), sorted(engine.docids()))
        for d in docs:
            from collections import Counter

            self.assertEqual(dict(Counter(d["contents"].split())), engine.doc_vector(d["id"]))


class SanityTest(unittest.TestCase):
    """T02-07：健全性檢查的元件與 fixture 端對端（Pyserini run 不存在時該項 SKIP）。"""

    # docid 用 2 個字元（與 fixture 同寬）：ranx 依 docid 字串寬度分別以 numba 編譯，換寬度會多花數秒
    QRELS = {"q1": {"d1": 2, "d2": 1, "d3": 0}, "q2": {"d9": 0}}

    def test_judged_at_k(self) -> None:
        res = {"q1": [("d1", 3.0), ("d8", 2.0), ("d3", 1.0)], "q2": []}
        self.assertEqual(vf.judged_at_k(res, self.QRELS, 10), {"q1": 0.2, "q2": 0.0})
        self.assertEqual(vf.judged_at_k(res, self.QRELS, 2), {"q1": 0.5, "q2": 0.0})

    def test_oracle_and_random_runs(self) -> None:
        self.assertEqual(vf.oracle_run(self.QRELS), {"q1": [("d1", 2.0), ("d2", 1.0)], "q2": []})
        r1 = vf.random_run([str(i) for i in range(50)], ["q1", "q2"], 10, seed=42)
        self.assertEqual(r1, vf.random_run([str(i) for i in range(50)], ["q1", "q2"], 10, seed=42))
        self.assertEqual([len(v) for v in r1.values()], [10, 10])
        self.assertEqual(len({d for d, _ in r1["q1"]}), 10)

    def test_effectiveness(self) -> None:
        means, per = vf.effectiveness(vf.oracle_run(self.QRELS), self.QRELS, threshold=1)
        self.assertEqual(per["ndcg@10"], {"q1": 1.0, "q2": 0.0})
        self.assertEqual(means["ndcg@10"], 0.5)  # 沒有相關文件的 q2 以 0 計入
        _, per2 = vf.effectiveness({"q1": [("d2", 2.0), ("d1", 1.0)]}, self.QRELS, threshold=2)
        self.assertEqual(per2["recall@100"]["q1"], 1.0)  # 門檻 2：只有 d1 相關
        self.assertEqual(per2["map"]["q1"], 0.5)

    def test_ties_follow_sort_key(self) -> None:
        """D-36：交給 ranx 前依 `api.sort_key` 排序；ranx 自己的同分順序與契約不同。"""
        # docid 寬度沿用 fixture 已有的 2、3 個字元（避免 ranx 為新寬度重新編譯）
        qrels = {"near": {"10": 2}, "long": {"100": 1}}
        docs = [str(i) for i in range(100, 1000)]
        res = {
            # 分數只差 1e-9：四捨五入 6 位後同分 → docid 字串升冪，"10" 排第一
            "near": [("11", 1.0 + 1e-9), ("10", 1.0)],
            # 900 篇完全同分 → "100" 排第一（ranx 的排序不穩定，不保留輸入順序）
            "long": [(d, 1.0) for d in docs],
        }
        self.assertEqual(vf.ndcg10(res, qrels), {"near": 1.0, "long": 1.0})
        _, per = vf.effectiveness(res, qrels, threshold=1)
        self.assertEqual(per["ndcg@10"], {"near": 1.0, "long": 1.0})
        self.assertEqual(per["map"], {"near": 1.0, "long": 1.0})

    def test_ranx_run_ranks(self) -> None:
        run = vf.ranx_run({"q": [("b", 1.0), ("a", 1.0), ("c", 2.0)], "e": []}, ["q", "e", "missing"])
        self.assertEqual(list(run["q"]), ["c", "a", "b"])
        self.assertGreater(run["q"]["c"], run["q"]["a"])
        self.assertGreater(run["q"]["a"], run["q"]["b"])
        self.assertEqual(run["e"], {})
        self.assertEqual(run["missing"], {})

    def _cfg(self, tmp: str):
        from qe_ir.core.config import Config

        data = json.loads(json.dumps(test_config().data))
        data["verify"]["dir"] = str(Path(tmp) / "verify")
        return Config(data, test_config().root)

    def test_fixture_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp)
            rows, checks = vf.sanity(cfg, "fixture")
            status = {c[1]: c[0] for c in checks}
            self.assertEqual(status["oracle nDCG@10 = 1"], vf.PASS)
            self.assertEqual(status["高於隨機 run"], vf.PASS)
            self.assertEqual(status["Pyserini run"], vf.SKIP)  # 暫存目錄沒有 Pyserini run
            self.assertNotIn(vf.FAIL, status.values())
            metrics = {(r, m): v for _, r, m, v in rows}
            self.assertEqual(metrics[("ours", "ndcg@10")], 1.0)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(vf._run_sanity(cfg, argparse.Namespace(query_set="fixture")), 0)
            self.assertIn("0 個 FAIL", out.getvalue())
            with (Path(tmp) / "verify" / "sanity.csv").open(encoding="utf-8", newline="") as fh:
                self.assertTrue(all(r["query_set"] == "fixture" for r in csv.DictReader(fh)))

    def test_broken_evaluation_is_fail(self) -> None:
        # oracle 拿不到 1（例：評估流程讀錯 qrels）→ FAIL，exit code 1
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(vf, "oracle_run", side_effect=lambda qrels: {q: [] for q in qrels}):
            cfg = self._cfg(tmp)
            _, checks = vf.sanity(cfg, "fixture")
            self.assertEqual({c[1]: c[0] for c in checks}["oracle nDCG@10 = 1"], vf.FAIL)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(vf._run_sanity(cfg, argparse.Namespace(query_set="fixture")), 1)


    def test_meta_without_index_dir_gives_clear_error(self) -> None:
        """run 以 --corpus 在記憶體中產生時 meta 沒有 extra.index.dir：明確的錯誤訊息，不是 KeyError。"""
        from qe_ir.experiments import runs

        with tempfile.TemporaryDirectory() as tmp:
            cfg = self._cfg(tmp)
            cfg.data["data"]["processed_dir"] = str(fixture_path("processed"))
            cfg.data["paths"]["runs_dir"] = str(Path(tmp) / "runs")
            with contextlib.redirect_stdout(io.StringIO()):
                runs.run(argparse.Namespace(model="bm25", variant=None, queries=fixture_path("processed", "queries.tsv"),
                                            corpus=FIXTURE_CORPUS, out_dir=Path(tmp) / "runs", grid=False))
            with self.assertRaisesRegex(vf.SanityError, r"extra\.index\.dir.*index build"):
                vf.sanity(cfg, "wands")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(vf._run_sanity(cfg, argparse.Namespace(query_set="wands")), 1)
            self.assertIn("[FAIL] 無法進行健全性檢查", out.getvalue())
            # meta 指向不存在的索引
            meta_file = Path(tmp) / "runs" / "wands__bm25__none__base.meta.json"
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            meta["extra"]["index"] = {"dir": str(Path(tmp) / "no-index")}
            meta_file.write_text(json.dumps(meta), encoding="utf-8")
            with self.assertRaisesRegex(vf.SanityError, "docids.json"):
                vf.sanity(cfg, "wands")


class CommandTest(unittest.TestCase):

    def test_pyserini_missing(self) -> None:
        with mock.patch.object(vf, "pyserini_available", return_value=False), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(vf.run(argparse.Namespace(action="pyserini", query_set="fixture", rebuild=False)), 2)
        self.assertIn("--group verify", err.getvalue())


@unittest.skipUnless(vf.pyserini_available(), "需要 Pyserini 與 Java（uv sync --group verify；CI 不安裝）")
class PyseriniFixtureTest(unittest.TestCase):
    """fixture 上可建 Pyserini 索引並查詢；名次與正式引擎完全相同，分數在 float32 精度內相同。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        work = Path(cls._tmp.name)
        cls.engine = api.open_engine("index", corpus_path=FIXTURE_CORPUS, cfg=test_config())
        vf.write_collection(cls.engine, work / "collection")
        vf.build_pyserini_index(work / "collection", work / "lucene", threads=1)
        cls.tokens = {q["qid"]: api.analyze(q["query"]) for q in load_queries()}
        cls.tokens["pillow"] = ["pillow"]
        cls.raw = vf.lucene_search(work / "lucene", cls.tokens, cls.engine.k1, cls.engine.b, 1000)
        cls.api_hits = vf.pyserini_search(work / "lucene", cls.tokens, cls.engine.k1, cls.engine.b, 1000, 1)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_same_ranking_and_scores(self) -> None:
        for qid, toks in self.tokens.items():
            ours = self.engine.search(dict(__import__("collections").Counter(toks)), "bm25")
            theirs = vf.resort(self.raw[qid])
            with self.subTest(qid=qid):
                self.assertEqual([d for d, _ in ours], [d for d, _ in theirs])
                for (_, s1), (_, s2) in zip(ours, theirs):
                    self.assertAlmostEqual(s1, s2, delta=1e-5 * max(1.0, s1))  # Lucene 以 float32 計分

    def test_ties_preserved(self) -> None:
        scores = dict(self.raw["pillow"])
        self.assertEqual(scores["21"], scores["100"])  # 內容相同的文件在 Lucene 原始分數中同分

    def test_api_consistency(self) -> None:
        self.assertEqual(vf.api_consistency(self.raw, self.api_hits), 1.0)


if __name__ == "__main__":
    unittest.main()
