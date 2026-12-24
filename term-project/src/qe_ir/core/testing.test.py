"""fixture 的契約測試（T00-02）：原始格式、處理後格式、假 expansion 與 Mock LLM 回應。

也檢查 fixture 確實涵蓋 docs/reports/data_report.md 發現的特殊情況，避免日後修改 fixture 時不小心刪掉。
"""

from __future__ import annotations

import csv
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api

from qe_ir.data import wands
from qe_ir.core.testing import (EXPANSION_METHODS, fixture_path, fixtures_dir, load_corpus, load_expansions, load_qrels,
                           fixture_vocabulary, load_queries, regenerate_fixture_expansions, test_config)


def _read_raw(name: str) -> list[dict[str, str]]:
    with fixture_path("raw", name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


class PathTest(unittest.TestCase):
    def test_fixtures_dir_from_config(self) -> None:
        self.assertEqual(fixtures_dir(), test_config().root / test_config().get("paths", "fixtures_dir"))
        self.assertTrue(fixtures_dir().is_dir())


class RawFormatTest(unittest.TestCase):
    """原始格式與 dataset/raw/ 完全相同：tab 分隔、UTF-8、欄名（含 `category hierarchy` 的空格）。"""

    def test_headers_match_wands(self) -> None:
        expected = {
            "product.csv": [c if c != "category_hierarchy" else "category hierarchy"
                            for c in wands.EXPECTED_COLUMNS["product.csv"]],
            "query.csv": wands.EXPECTED_COLUMNS["query.csv"],
            "label.csv": wands.EXPECTED_COLUMNS["label.csv"],
        }
        for name, cols in expected.items():
            with self.subTest(file=name):
                path = fixture_path("raw", name)
                self.assertEqual(path.read_text(encoding="utf-8").splitlines()[0].split("\t"), cols)
                self.assertEqual(wands.detect_delimiter(path), "\t")
                enc = wands.detect_encoding(path)
                self.assertTrue(enc["utf8_ok"])
                self.assertFalse(enc["bom"] or enc["crlf"])

    def test_inspector_runs_on_fixture(self) -> None:
        r = wands.inspect_raw(fixture_path("raw"), fixture_path("README.md"), n_samples=1)
        p = r["files"]["product.csv"]
        self.assertEqual((p["rows"], p["missing_columns"], p["extra_columns"]), (10, [], []))
        self.assertEqual(r["files"]["query.csv"]["rows"], 4)

    def test_special_cases_covered(self) -> None:
        prod = _read_raw("product.csv")
        cls = [p["product_class"] for p in prod]
        cat = [p["category hierarchy"] for p in prod]
        feats = "|".join(p["product_features"] for p in prod).split("|")
        self.assertTrue(any("|" in c for c in cls), "product_class 多值")
        self.assertTrue(any(any("/" in lv for lv in c.split(" / ")) for c in cat), "層名含 /")
        self.assertTrue(all(" / " in c for c in cat if c.count("/") > 1 and "A/V" not in c))
        self.assertTrue(any(":" in f and " : " not in f for f in feats), "attr:value")
        self.assertTrue(any(" : " in f for f in feats), "attr : value")
        self.assertTrue(any(f.endswith(" : yes") for f in feats) and any(f.endswith(" : no") for f in feats))
        self.assertTrue(any(f.startswith(" : ") for f in feats), "空 attribute")
        for p in prod:  # name、description、features 小寫；class、category 保留大小寫
            for col in ("product_name", "product_description", "product_features"):
                self.assertEqual(p[col], p[col].lower())
        self.assertTrue(all(c[:1].isupper() for c in cls + cat if c))
        self.assertTrue(any(not p[c] for p in prod for c in ("product_class", "category hierarchy",
                                                              "product_description")), "缺值")
        names = Counter((p["product_name"], p["product_description"], p["product_features"]) for p in prod)
        self.assertIn(2, names.values(), "內容完全相同的兩篇（同分測試）")
        lens = [len(p["product_description"].split()) for p in prod]
        self.assertGreaterEqual(max(lens), 50, "長度差異明顯")

    def test_labels(self) -> None:
        labels = _read_raw("label.csv")
        pairs = Counter((r["query_id"], r["product_id"]) for r in labels)
        dups = [p for p, n in pairs.items() if n > 1]
        self.assertTrue(dups, "重複標註")
        by_pair: dict[tuple[str, str], set[str]] = {}
        for r in labels:
            by_pair.setdefault((r["query_id"], r["product_id"]), set()).add(r["label"])
        self.assertTrue(any(len(by_pair[p]) > 1 for p in dups), "標註互相矛盾的重複")
        self.assertTrue(any(len(by_pair[p]) == 1 for p in dups), "標註一致的重複")
        pids = {p["product_id"] for p in _read_raw("product.csv")}
        self.assertTrue({r["product_id"] for r in labels} <= pids)

    def test_qids_not_contiguous(self) -> None:
        qids = [int(q["query_id"]) for q in _read_raw("query.csv")]
        self.assertEqual(qids, [0, 3, 7, 12])
        self.assertTrue(any(not q["query_class"] for q in _read_raw("query.csv")), "query_class 缺值")


class ProcessedFormatTest(unittest.TestCase):
    """CONTRACTS §2 的 corpus、queries、qrels。"""

    def test_corpus_contract(self) -> None:
        corpus = load_corpus()
        self.assertEqual(len(corpus), 10)
        self.assertEqual(len({d["id"] for d in corpus}), 10)
        raw = {p["product_id"]: p for p in _read_raw("product.csv")}
        mapping = {"name": "product_name", "class": "product_class", "category": "category hierarchy",
                   "description": "product_description"}
        for d in corpus:
            with self.subTest(id=d["id"]):
                self.assertEqual(list(d), ["id", *api.FIELDS, "contents"])
                self.assertTrue(all(isinstance(v, str) for v in d.values()))
                self.assertEqual(d["contents"], "\n".join(d[f] for f in api.FIELDS))
                for f, col in mapping.items():  # 與原始格式一致；缺值為空字串
                    self.assertEqual(d[f], raw[d["id"]][col])
                # features 依 D-09 篩選（DECISIONS 2026-12-15）：以性質檢查，不重算規則。
                # 每個片段是原始 pair 的原文，或值為 yes 的 pair 的 attribute；值為 no 的 pair 不出現。
                pairs = [p.strip() for p in raw[d["id"]]["product_features"].split("|")]
                split = [tuple(x.strip() for x in p.split(":", 1)) for p in pairs if ":" in p]
                yes_attrs = {a for a, v in split if v == "yes" and a}
                kept = d["features"].split("|") if d["features"] else []
                for piece in kept:
                    self.assertTrue(piece in pairs and not piece.endswith((": yes", ":yes"))
                                    or piece in yes_attrs, piece)
                self.assertFalse(any(v == "no" for v in
                                     (x.split(":", 1)[1].strip() for x in kept if ":" in x)))
                self.assertEqual(len(kept), len(pairs) - sum(1 for _, v in split if v == "no")
                                 - sum(1 for a, v in split if v == "yes" and not a))

    def test_queries_contract(self) -> None:
        header = fixture_path("processed", "queries.tsv").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(header, "qid\tquery\tquery_class")
        qs = load_queries()
        raw = _read_raw("query.csv")
        self.assertEqual([(q["qid"], q["query"], q["query_class"]) for q in qs],
                         [(r["query_id"], r["query"], r["query_class"]) for r in raw])

    def test_qrels_contract(self) -> None:
        grade = test_config().get("eval", "grade_map")
        lines = fixture_path("processed", "qrels.tsv").read_text(encoding="utf-8").splitlines()
        for line in lines:
            cols = line.split(" ")
            self.assertEqual(len(cols), 4)
            self.assertEqual(cols[1], "0")
            int(cols[3])
        qrels = load_qrels()
        self.assertEqual(len(lines), sum(len(v) for v in qrels.values()), "每個 (qid, docid) 只有一列")
        # 機械式轉檔：去重規則暫定取最高 grade（待成員 B 確認，見 fixtures/README.md）
        expected: dict[str, dict[str, int]] = {}
        for r in _read_raw("label.csv"):
            g = grade[r["label"]]
            cur = expected.setdefault(r["query_id"], {})
            cur[r["product_id"]] = max(cur.get(r["product_id"], -1), g)
        self.assertEqual(qrels, expected)
        corpus_ids = {d["id"] for d in load_corpus()}
        for qid, docs in qrels.items():
            self.assertTrue(set(docs) <= corpus_ids)
            self.assertTrue(any(g >= test_config().get("eval", "binary_threshold") for g in docs.values()),
                            f"qid {qid} 至少一個相關")


class ExpansionFormatTest(unittest.TestCase):
    """CONTRACTS §3：三種方法各一份假 expansion jsonl。"""

    def test_expansion_contract(self) -> None:
        qids = {q["qid"]: q["query"] for q in load_queries()}
        vocab = fixture_vocabulary()
        for method in ("rocchio", "rm3", "llm"):
            recs = load_expansions(method)
            with self.subTest(method=method):
                self.assertEqual([r["qid"] for r in recs], list(qids))
                for r in recs:
                    self.assertEqual(set(r), {"qid", "query", "method", "orig", "expansion", "raw", "meta"})
                    self.assertEqual(r["method"], method)
                    self.assertEqual(r["query"], qids[r["qid"]])
                    for key in ("orig", "expansion"):
                        w = r[key]
                        self.assertTrue(w and all(v >= 0 for v in w.values()))
                        self.assertAlmostEqual(sum(w.values()), 1.0, delta=1e-5)  # 6 位小數的捨入誤差
                    # term 必須是 analyze() 對原始文字的輸出；analyze() 不冪等（Porter），不能以 analyze(t) == [t] 檢查
                    self.assertEqual(set(r["orig"]), set(api.analyze(r["query"])))
                    if method == "llm":
                        self.assertLessEqual(set(r["expansion"]), set(api.analyze(r["raw"])))
                    else:  # 真實的 Rocchio／RM3 擴展詞取自 doc_vector，本來就是索引詞
                        self.assertLessEqual(set(r["expansion"]), vocab)
                    self.assertIn("analyzer_ver", r["meta"])
                    self.assertIn("params", r["meta"])
                    self.assertIn("ts", r["meta"])
                    if method == "llm":
                        self.assertIsInstance(r["raw"], str)
                        self.assertIn("model", r["meta"])
                        self.assertIn("prompt_ver", r["meta"])
                    else:
                        self.assertIsNone(r["raw"])

    def test_expansions_match_current_analyzer(self) -> None:
        """analyzer_ver 改變後必須重產假 expansion（plans/T02-ranking.md §9）：檔案 = 以目前 analyze() 重算的結果。"""
        regenerated = regenerate_fixture_expansions(write=False)
        for method in EXPANSION_METHODS:
            for got, want in zip(load_expansions(method), regenerated[method], strict=True):
                with self.subTest(method=method, qid=got["qid"]):
                    self.assertEqual(got["meta"]["analyzer_ver"], api.analyzer_ver(),
                                     "假 expansion 已失效，請以 testing.regenerate_fixture_expansions(write=True) 重產")
                    for key in ("orig", "expansion"):
                        self.assertEqual(set(got[key]), set(want[key]))
                        for t, w in want[key].items():
                            self.assertAlmostEqual(got[key][t], w, delta=1e-5)  # 6 位小數重新正規化的捨入

    def test_mock_llm_responses_match_llm_expansion(self) -> None:
        mock = json.loads(fixture_path("llm", "mock_responses.json").read_text(encoding="utf-8"))
        for r in load_expansions("llm"):
            self.assertEqual(mock["responses"][r["query"]], r["raw"])


if __name__ == "__main__":
    unittest.main()
