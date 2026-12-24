"""`qe_ir/engine/rank.py` 測試（T02-03）：fixture 上 BM25 與 stub 一致、排序與截斷、open_engine("index")、`run` 子命令。"""

from __future__ import annotations

import argparse
import contextlib
import copy
from collections import Counter

import numpy as np
import io
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api

from qe_ir.experiments import runs
from qe_ir.core.config import Config
from qe_ir.engine.index import Index
from qe_ir.engine.rank import RankEngine
from qe_ir.engine.stub import StubEngine
from qe_ir.core.testing import (TOL, EngineContract, fixture_path, fixture_weighted_queries, load_corpus, load_queries,
                           reference_engine, test_config)

FIXTURE_CORPUS = fixture_path("processed", "corpus.jsonl")


def fixture_engine() -> RankEngine:
    return api.open_engine("index", corpus_path=FIXTURE_CORPUS, cfg=test_config())


class ModelsMatchStubTest(unittest.TestCase):
    """fixture 上四個 model 的分數與名次皆與 stub 一致（≤ TOL）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = fixture_engine()
        cls.ref = reference_engine()
        cls.queries = fixture_weighted_queries()

    def test_scores_match_stub(self) -> None:
        for model in api.MODELS:
            for q in self.queries + [{"pillow": 1.0}, {"red": 1.0, "sofa": 2.0}]:
                with self.subTest(model=model, query=q):
                    got, want = self.engine.search(q, model), self.ref.search(q, model)
                    self.assertEqual([d for d, _ in got], [d for d, _ in want])  # 名次也相同
                    for (_, g), (_, w) in zip(got, want):
                        self.assertAlmostEqual(g, w, delta=TOL)

    def test_format_and_order(self) -> None:
        for model in api.MODELS:
            for q in self.queries:
                res = self.engine.search(q, model)
                self.assertEqual(res, sorted(res, key=api.sort_key))
                self.assertTrue(all(isinstance(d, str) and isinstance(s, float) and s > 0 for d, s in res))

    def test_k_is_prefix(self) -> None:
        for model in api.MODELS:
            for q in self.queries:
                full = self.engine.search(q, model)
                for k in range(1, len(full) + 2):
                    self.assertEqual(self.engine.search(q, model, k=k), full[:k])

    def test_field_positions_align(self) -> None:
        """欄位 postings 對齊到 contents postings：同一 (詞, 文件)，且 contents tf = 各欄位 tf 相加。"""
        c = self.engine.index.fields["contents"]
        terms = np.repeat(np.arange(len(c.df)), c.df)
        total = np.zeros(len(c.post_doc), dtype=np.int64)
        for f in api.FIELDS:
            fi = self.engine.index.fields[f]
            pos = self.engine._field_positions(f)
            np.testing.assert_array_equal(c.post_doc[pos], fi.post_doc)
            np.testing.assert_array_equal(terms[pos], np.repeat(np.arange(len(fi.df)), fi.df))
            np.add.at(total, pos, fi.post_tf)
        np.testing.assert_array_equal(total, c.post_tf)

    def test_linear_in_query_weights(self) -> None:
        s1, s2 = dict(self.engine.search({"red": 1.0}, "bm25")), dict(self.engine.search({"sofa": 2.0}, "bm25"))
        both = dict(self.engine.search({"red": 1.0, "sofa": 2.0}, "bm25"))
        for d in set(s1) | set(s2):
            self.assertAlmostEqual(both[d], s1.get(d, 0) + s2.get(d, 0), delta=TOL)
        scaled = dict(self.engine.search({"red": 3.0, "sofa": 6.0}, "bm25"))
        for d, s in both.items():
            self.assertAlmostEqual(scaled[d], 3 * s, delta=TOL)

    def test_ties_and_edge_cases(self) -> None:
        order = [d for d, _ in self.engine.search({"pillow": 1.0}, "bm25")]
        self.assertLess(order.index("100"), order.index("21"))  # 同分 → docid 字串升冪
        self.assertEqual(self.engine.search({}, "bm25"), [])
        self.assertEqual(self.engine.search({"no-such-term-xyz": 1.0}, "bm25"), [])
        self.assertEqual(self.engine.search({"red": 0.0}, "bm25"), [])
        for bad in ({"red": -0.1}, {"red": math.nan}, {"red": math.inf}, {"": 1.0}):
            with self.assertRaises(ValueError):
                self.engine.search(bad, "bm25")
        for bad_k in (0, -1, 1.5):
            with self.assertRaises(ValueError):
                self.engine.search({"red": 1.0}, "bm25", k=bad_k)
        with self.assertRaises(ValueError):
            self.engine.search({"red": 1.0}, "bm99")

    def test_search_text(self) -> None:
        for q in load_queries():
            self.assertEqual(self.engine.search_text(q["query"], "bm25"),
                             self.engine.search(dict(Counter(api.analyze(q["query"]))), "bm25"))

    def test_deterministic(self) -> None:
        q = self.queries[1]
        self.assertEqual(self.engine.search(q, "bm25"), self.engine.search(q, "bm25"))



class ModelEdgeCaseTest(unittest.TestCase):
    """邊界：某欄位在全部文件都空白（avglen = 0）、VSM 文件向量長度為 0（所有詞 df = N）。與 stub 比對。"""

    def _engines(self, docs):
        for d in docs:
            d["contents"] = "\n".join(d[f] for f in api.FIELDS)
        cfg = test_config()
        params = (cfg.get("rank", "k1"), cfg.get("rank", "b"), cfg.get("rank", "field_weights"))
        return RankEngine(Index.build(docs), *params), StubEngine(docs, *params)

    def test_empty_field_and_zero_norm(self) -> None:
        docs = [{"id": "a", "name": "oak table", "class": "", "category": "furniture", "description": "", "features": ""},
                {"id": "b", "name": "oak desk", "class": "", "category": "furniture", "description": "oak", "features": ""},
                {"id": "c", "name": "", "class": "", "category": "furniture", "description": "", "features": ""}]
        engine, ref = self._engines(docs)
        for model in api.MODELS:
            for text in ("oak", "furniture", "oak table desk furniture", "chair"):
                q = dict(Counter(api.analyze(text)))
                with self.subTest(model=model, text=text):
                    got, want = engine.search(q, model), ref.search(q, model)
                    self.assertEqual([d for d, _ in got], [d for d, _ in want])
                    for (_, g), (_, w) in zip(got, want):
                        self.assertAlmostEqual(g, w, delta=TOL)
        # furniture 出現在每一篇 → VSM idf = 0；文件 c 只有 furniture → ‖d‖ = 0，任何 query 都不應出現
        self.assertNotIn("c", dict(engine.search({api.analyze("furniture")[0]: 1.0}, "vsm")))


class TopKTiesTest(unittest.TestCase):
    """第 k 名附近大量同分：截斷前的候選必須包含所有同分文件，再依 docid 字串排序。"""

    def test_many_ties_at_cutoff(self) -> None:
        docs = [{"id": str(i), "name": "oak table", "class": "", "category": "", "description": "", "features": ""}
                for i in range(30)]
        docs += [{"id": "x", "name": "oak table oak", "class": "", "category": "", "description": "", "features": ""}]
        for d in docs:
            d["contents"] = "\n".join(d[f] for f in api.FIELDS)
        cfg = test_config()
        engine = RankEngine(Index.build(docs), cfg.get("rank", "k1"), cfg.get("rank", "b"),
                            cfg.get("rank", "field_weights"))
        ref = StubEngine(
            docs, cfg.get("rank", "k1"), cfg.get("rank", "b"), cfg.get("rank", "field_weights"))
        q = {api.analyze("table")[0]: 1.0}  # 索引詞（stem 後的 tabl），不是原文
        self.assertEqual(len(engine.search(q, "bm25")), 31)
        for k in (1, 2, 5, 12, 31, 100):
            with self.subTest(k=k):
                got = engine.search(q, "bm25", k=k)
                self.assertEqual([d for d, _ in got], [d for d, _ in ref.search(q, "bm25", k=k)])
        # 30 篇同分：依字串排序 "0" < "1" < "10" < "11" …
        self.assertEqual([d for d, _ in engine.search(q, "bm25", k=4)], ["0", "1", "10", "11"])


class OpenEngineTest(unittest.TestCase):
    def test_in_memory_and_from_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = copy.deepcopy(test_config().data)
            data["index"]["dir"] = str(Path(tmp) / "indexes")
            cfg = Config(data, test_config().root)
            with self.assertRaises(FileNotFoundError):
                api.open_engine("index", cfg=cfg)
            from qe_ir.engine.index import build_from_corpus, default_index_dir

            build_from_corpus(FIXTURE_CORPUS, cfg).save(default_index_dir(cfg, api.analyzer_ver()))
            disk = api.open_engine("index", cfg=cfg)
            mem = api.open_engine("index", corpus_path=FIXTURE_CORPUS, cfg=cfg)
            self.assertEqual(disk.analyzer_ver, api.analyzer_ver())
            for q in fixture_weighted_queries():
                self.assertEqual(disk.search(q, "bm25"), mem.search(q, "bm25"))

    def test_unknown_kind(self) -> None:
        with self.assertRaises(ValueError):
            api.open_engine("lucene", cfg=test_config())


class RunCommandTest(unittest.TestCase):
    def test_run_on_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(model="bm25", variant=None, queries=fixture_path("processed", "queries.tsv"),
                                      corpus=FIXTURE_CORPUS, out_dir=Path(tmp), grid=False)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(runs.run(args), 0)
            path = Path(tmp) / "wands__bm25__none__base.trec"
            self.assertIn("p95", out.getvalue())
            self.assertEqual(runs.validate_run(path, depth=1000), [])
            meta = runs.read_meta(path)
            self.assertEqual(meta["analyzer_ver"], api.analyzer_ver())
            self.assertEqual(meta["extra"]["model"], "bm25")
            self.assertLessEqual({"total_s", "p50_ms", "p95_ms"}, set(meta["extra"]["timing"]))
            ref = reference_engine()
            got = runs.read_run(path)
            for q in load_queries():
                want = ref.search_text(q["query"], "bm25")
                self.assertEqual([d for d, _ in got.get(q["qid"], [])], [d for d, _ in want])
                for (_, g), (_, w) in zip(got.get(q["qid"], []), want):
                    self.assertAlmostEqual(g, w, delta=1e-6)  # run 檔寫 6 位小數

    def test_default_variant(self) -> None:
        w = test_config().get("rank", "field_weights")
        self.assertEqual(runs.default_variant("bm25", w), "base")
        self.assertEqual(runs.default_variant("bm25f_a", w), "w32211")

    def test_requires_model(self) -> None:
        args = argparse.Namespace(model=None, variant=None, queries=None, corpus=None, out_dir=None, grid=False)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(runs.run(args), 2)
            # T04-03 起 --grid 已實作：不合法的輸入（--only 指定不存在的 run）同樣回傳 2，且不會寫任何檔案
            self.assertEqual(runs.run(argparse.Namespace(**{**vars(args), "grid": True,
                                                            "only": ["nope__bm25__none__x"]})), 2)


class ExplainTest(unittest.TestCase):
    """explain 與 stub 的拆解逐項一致（詞、欄位、貢獻），且加總 = search 分數。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = fixture_engine()
        cls.ref = reference_engine()

    def test_items_match_stub(self) -> None:
        for model in api.MODELS:
            for q in fixture_weighted_queries():
                for docid in self.ref.docids():
                    with self.subTest(model=model, query=q, docid=docid):
                        got, want = self.engine.explain(q, docid, model), self.ref.explain(q, docid, model)
                        self.assertEqual([(i.term, i.field) for i in got.items], [(i.term, i.field) for i in want.items])
                        for gi, wi in zip(got.items, want.items):
                            self.assertAlmostEqual(gi.contribution, wi.contribution, delta=TOL)
                            self.assertEqual(gi.query_weight, wi.query_weight)
                        self.assertAlmostEqual(got.score, want.score, delta=TOL)

    def test_details(self) -> None:
        ex = self.engine.explain({"red": 1.0}, "3", "bm25f_a")
        self.assertTrue(ex.items)
        for item in ex.items:
            self.assertLessEqual({"tf", "len", "avglen", "w", "idf", "tf_tilde"}, set(item.details))
        self.assertEqual(self.engine.explain({"no-such-term-xyz": 1.0}, "3", "bm25").items, ())
        with self.assertRaises(ValueError):
            self.engine.explain({"red": 1.0}, "3", "bm99")
        with self.assertRaises(ValueError):
            self.engine.explain({"red": -1.0}, "3", "bm25")


class DocCorpusTest(unittest.TestCase):
    """`doc()` 讀索引 meta 記錄的 corpus：corpus 改過或沒有紀錄時 raise RuntimeError（API.md `doc`）。"""

    def test_corpus_changed_after_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus.jsonl"
            corpus.write_bytes(FIXTURE_CORPUS.read_bytes())
            engine = api.open_engine("index", corpus_path=corpus, cfg=test_config())
            with corpus.open("a", encoding="utf-8") as fh:
                fh.write("\n")
            with self.assertRaises(RuntimeError):
                engine.doc("3")

    def test_corpus_loaded_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus.jsonl"
            corpus.write_bytes(FIXTURE_CORPUS.read_bytes())
            engine = api.open_engine("index", corpus_path=corpus, cfg=test_config())
            name = engine.doc("3")["name"]
            corpus.unlink()
            self.assertEqual(engine.doc("3")["name"], name)

    def test_index_without_corpus_meta(self) -> None:
        cfg = test_config()
        index = Index.build(load_corpus(), api.analyze, api.analyzer_ver())
        engine = RankEngine(index, cfg.get("rank", "k1"), cfg.get("rank", "b"), cfg.get("rank", "field_weights"))
        with self.assertRaises(RuntimeError):
            engine.doc("3")


class RankContractTest(EngineContract, unittest.TestCase):
    """CONTRACTS §5 契約測試：正式引擎通過全部項目（T02-05 起沒有任何 skip）。"""

    def make_engine(self):
        return fixture_engine()


if __name__ == "__main__":
    unittest.main()
