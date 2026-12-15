"""`qe_ir/index.py` 測試（T02-02）：fixture 上與 stub 一致、序列化 round-trip、錯誤處理、子命令。"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir import api
from qe_ir import index as ix
from qe_ir.testing import TOL, EngineContract, fixture_path, load_corpus, reference_engine


def fixture_index() -> ix.Index:
    return ix.Index.build(load_corpus())


class MatchesStubTest(unittest.TestCase):
    """fixture 上 df、cf、doc_vector、collection_stats 與 stub 完全一致。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.index = fixture_index()
        cls.ref = reference_engine()

    def test_doc_vectors(self) -> None:
        self.assertEqual(sorted(self.index.docids()), sorted(self.ref.docids()))  # 順序不在契約內
        for docid in self.ref.docids():
            for f in api.ALL_FIELDS:
                with self.subTest(docid=docid, field=f):
                    self.assertEqual(self.index.doc_vector(docid, f), self.ref.doc_vector(docid, f))

    def test_collection_stats(self) -> None:
        for f in api.ALL_FIELDS:
            with self.subTest(field=f):
                got, want = self.index.collection_stats(f), self.ref.collection_stats(f)
                self.assertEqual((got.field, got.num_docs, got.total_terms), (want.field, want.num_docs, want.total_terms))
                self.assertEqual(dict(got.df), dict(want.df))
                self.assertEqual(dict(got.cf), dict(want.cf))
                self.assertAlmostEqual(got.avg_len, want.avg_len, delta=TOL)

    def test_postings_consistent_with_forward(self) -> None:
        for f, fi in self.index.fields.items():
            with self.subTest(field=f):
                for term_id, term in enumerate(self.index.vocab):
                    docs, tfs = fi.postings(term_id)
                    self.assertTrue(np.all(np.diff(docs) > 0), "同一詞內 doc 遞增")
                    for d, tf in zip(docs.tolist(), tfs.tolist()):
                        self.assertEqual(self.index.doc_vector(self.index.docids()[d], f)[term], tf)
                self.assertEqual(fi.doc_len.tolist(),
                                 [sum(self.index.doc_vector(d, f).values()) for d in self.index.docids()])

    def test_vocab_sorted_and_meta(self) -> None:
        self.assertEqual(self.index.vocab, sorted(self.index.vocab))
        self.assertEqual(self.index.analyzer_ver, api.analyzer_ver())
        self.assertEqual(self.index.meta["fields"], list(api.ALL_FIELDS))
        self.assertEqual(self.index.meta["num_docs"], 10)
        self.assertEqual(self.index.meta["vocab_size"], len(self.index.vocab))


class EdgeCaseTest(unittest.TestCase):
    def test_empty_fields_and_empty_docs(self) -> None:
        docs = [{"id": "a", "name": "red sofa", "class": "", "category": "", "description": "", "features": ""},
                {"id": "b", "name": "", "class": "", "category": "", "description": "", "features": ""},
                {"id": "c", "name": "", "class": "", "category": "", "description": "", "features": "red"}]
        for d in docs:
            d["contents"] = "\n".join(d[f] for f in api.FIELDS)
        index = ix.Index.build(docs)
        self.assertEqual(index.doc_vector("b"), {})
        self.assertEqual(index.doc_vector("c", "features"), {"red": 1})
        self.assertEqual(index.doc_vector("c"), {"red": 1})
        self.assertEqual(index.fields["name"].doc_len.tolist(), [2, 0, 0])
        st = index.collection_stats("class")
        self.assertEqual((st.num_docs, st.total_terms, st.avg_len, dict(st.df)), (3, 0, 0.0, {}))
        self.assertEqual(index.collection_stats().df["red"], 2)

    def test_errors(self) -> None:
        index = fixture_index()
        with self.assertRaises(KeyError):
            index.doc_vector("no-such-doc")
        with self.assertRaises(ValueError):
            index.doc_vector("3", "title")
        with self.assertRaises(ValueError):
            index.collection_stats("title")
        doc = {"id": "1", **{f: "x" for f in api.ALL_FIELDS}}
        with self.assertRaises(ix.IndexFormatError):
            ix.Index.build([doc, doc])

    def test_custom_analyzer(self) -> None:
        index = ix.Index.build(load_corpus(fixture_path("hand", "corpus.jsonl")), analyzer=str.split, analyzer_ver="ws")
        self.assertEqual(index.analyzer_ver, "ws")
        self.assertIn("furniture", index.vocab)


class RoundTripTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name) / "idx"
        self.index = ix.build_from_corpus(fixture_path("processed", "corpus.jsonl"))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_save_load(self) -> None:
        self.index.save(self.dir)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         sorted(["meta.json", "docids.json", "vocab.json"] + [f"{f}.npz" for f in api.ALL_FIELDS]))
        loaded = ix.Index.load(self.dir, expect_analyzer_ver=api.analyzer_ver())
        self.assertEqual(loaded.meta, self.index.meta)
        self.assertEqual((loaded.docids(), loaded.vocab), (self.index.docids(), self.index.vocab))
        for f in api.ALL_FIELDS:
            for name, arr in self.index.fields[f].arrays().items():
                with self.subTest(field=f, array=name):
                    np.testing.assert_array_equal(loaded.fields[f].arrays()[name], arr)
            self.assertEqual(dict(loaded.collection_stats(f).df), dict(self.index.collection_stats(f).df))
        for d in self.index.docids():
            self.assertEqual(loaded.doc_vector(d), self.index.doc_vector(d))

    def test_meta_records_analyzer_and_corpus(self) -> None:
        meta = self.index.meta
        self.assertEqual(meta["analyzer_ver"], api.analyzer_ver())
        self.assertEqual(meta["analyzer_settings"]["stemming"], True)
        self.assertEqual(len(meta["corpus"]["sha256"]), 64)
        self.assertNotIn("k1", meta)  # 計分參數不進索引

    def test_no_overwrite_without_force(self) -> None:
        self.index.save(self.dir)
        with self.assertRaises(FileExistsError):
            self.index.save(self.dir)
        self.index.save(self.dir, overwrite=True)
        self.assertFalse(self.dir.with_name("idx.tmp").exists())

    def test_load_rejects_mismatch(self) -> None:
        self.index.save(self.dir)
        with self.assertRaises(ix.IndexFormatError):
            ix.Index.load(self.dir, expect_analyzer_ver="a0-other")
        meta = json.loads((self.dir / "meta.json").read_text(encoding="utf-8"))
        meta["format_version"] = 999
        (self.dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        with self.assertRaises(ix.IndexFormatError):
            ix.Index.load(self.dir)
        with self.assertRaises(FileNotFoundError):
            ix.Index.load(Path(self._tmp.name) / "nothing")


class CommandTest(unittest.TestCase):
    def test_build_and_info(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "idx"
            corpus = fixture_path("processed", "corpus.jsonl")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ix.run(argparse.Namespace(action="build", corpus=corpus, out=out, force=False)), 0)
                self.assertEqual(ix.run(argparse.Namespace(action="info", dir=out)), 0)
            self.assertIn("詞彙", buf.getvalue())
            self.assertIn("（一致）", buf.getvalue())
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ix.run(argparse.Namespace(action="build", corpus=corpus, out=out, force=False)), 1)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ix.run(argparse.Namespace(action="build", corpus=corpus, out=out, force=True)), 0)

    def test_default_dir(self) -> None:
        from qe_ir.testing import test_config

        d = ix.default_index_dir(test_config(), "a2-x")
        self.assertEqual(d.parts[-3:], ("indexes", "wands", "a2-x"))


_SEARCH = "Index 不提供 search；由 rank.test.py 的 RankContractTest 驗收"
_EXPLAIN = "Index 不提供 explain；由 rank.test.py 的 RankContractTest 驗收（T02-05）"


class IndexContractTest(EngineContract, unittest.TestCase):
    """CONTRACTS §5 契約測試中索引負責的部分（analyze、docids、doc_vector、collection_stats）。

    `Index` 本身沒有 search／explain，這些項目永遠 skip，由包住它的 `RankEngine`（rank.test.py）驗收。
    """

    def make_engine(self):
        return fixture_index()

    for _name in ("test_search_format_and_order", "test_search_matches_reference", "test_search_k_is_prefix",
                  "test_search_is_linear_in_query_weights", "test_search_ties_break_by_docid",
                  "test_search_edge_cases", "test_search_is_deterministic", "test_search_text_equals_search_on_tf"):
        locals()[_name] = unittest.skip(_SEARCH)(lambda self: None)
    for _name in ("test_explain_sums_to_search_score", "test_explain_fields_by_model", "test_explain_non_matching_doc"):
        locals()[_name] = unittest.skip(_EXPLAIN)(lambda self: None)
    del _name


if __name__ == "__main__":
    unittest.main()
