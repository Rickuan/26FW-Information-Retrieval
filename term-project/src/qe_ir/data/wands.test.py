"""`qe_ir/wands.py` 單元測試：schema 探查（T01-01）、轉檔（T01-02、T01-03）、驗證與統計（T01-04）。

不需要 WANDS：探查用暫存的極小 CSV；轉檔以 `fixtures/raw/` 跑完整流程，與 `fixtures/processed/` 逐位元組比對。
"""

from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd

from qe_ir.data import wands
from qe_ir.core.config import Config
from qe_ir.core.testing import fixture_path, test_config

PRODUCT = (
    "product_id\tproduct_name\tproduct_class\tcategory hierarchy\tproduct_description\t"
    "product_features\trating_count\taverage_rating\treview_count\n"
    "0\tred sofa\tSofas|Sectionals\tFurniture / Living Room / A/V Shelving\tnice sofa .\t"
    "color : red|width:30| : no\t1\t5.0\t1\n"
    "1\tblue chair\t\tFurniture / Chairs\t\tcolor : blue\t\t\t\n"
)
QUERY = "query_id\tquery\tquery_class\n0\tred sofa\tSofas\n5\tblue chair\t\n"
LABEL = (
    "id\tquery_id\tproduct_id\tlabel\n"
    "0\t0\t0\tExact\n1\t0\t1\tIrrelevant\n2\t0\t0\tPartial\n3\t5\t1\tIrrelevant\n"
)


class DataInspectTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.raw = Path(self._tmp.name)
        for name, text in [("product.csv", PRODUCT), ("query.csv", QUERY), ("label.csv", LABEL)]:
            (self.raw / name).write_text(text, encoding="utf-8")
        self.license = self.raw / "LICENSE"
        self.license.write_text("MIT License\n\nCopyright (c) 2021 x\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_lfs_pointer(self) -> None:
        ptr = self.raw / "ptr.csv"
        ptr.write_text("version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 1\n")
        self.assertTrue(wands.is_lfs_pointer(ptr))
        self.assertFalse(wands.is_lfs_pointer(self.raw / "product.csv"))

    def test_encoding_and_delimiter(self) -> None:
        enc = wands.detect_encoding(self.raw / "product.csv")
        self.assertTrue(enc["utf8_ok"])
        self.assertFalse(enc["bom"])
        self.assertEqual(wands.detect_delimiter(self.raw / "query.csv"), "\t")
        bad = self.raw / "bad.csv"
        bad.write_bytes(b"a\tb\n\xff\xfe\n")
        self.assertFalse(wands.detect_encoding(bad)["utf8_ok"])

    def test_normalize_column(self) -> None:
        self.assertEqual(wands.normalize_column("category hierarchy"), "category_hierarchy")
        self.assertEqual(wands.normalize_column(" product_id "), "product_id")

    def test_features(self) -> None:
        f = wands.inspect_features(pd.Series(["color : red|width:30| : no", "a:b:c|oops"]))
        self.assertEqual(f["pairs_total"], 5)
        self.assertEqual(f["pairs_tight_colon"], 2)       # width:30、a:b:c
        self.assertEqual(f["pairs_spaced_colon"], 2)      # color : red、 : no
        self.assertEqual(f["pairs_with_empty_attribute"], 1)
        self.assertEqual(f["pairs_with_multiple_colons"], 1)
        self.assertEqual(f["pairs_without_colon"], 1)
        self.assertEqual(f["pairs_yes_no_value"], 1)

    def test_category_splits_on_spaced_slash(self) -> None:
        c = wands.inspect_category(pd.Series(["Furniture / Living Room / A/V Shelving"]))
        self.assertEqual(c["depth_distribution"], {3: 1})
        self.assertEqual(c["level_names_containing_slash"], ["A/V Shelving"])

    def test_inspect_raw(self) -> None:
        r = wands.inspect_raw(self.raw, self.license, n_samples=1)
        p = r["files"]["product.csv"]
        self.assertEqual(p["rows"], 2)
        self.assertEqual(p["columns_differing_only_in_spelling"],
                         {"category hierarchy": "category_hierarchy"})
        self.assertEqual(p["missing_columns"], [])
        self.assertTrue(p["column_order_matches"])
        self.assertEqual(p["nulls"]["product_class"], 1)
        lb = r["labels"]
        self.assertEqual(lb["duplicate_pairs"], 1)
        self.assertEqual(lb["duplicate_pairs_conflicting"], 1)
        self.assertEqual(lb["queries_without_relevant"], [5])
        self.assertEqual(lb["label_product_not_in_corpus"], 0)
        self.assertEqual(r["text_style"]["product_class_multi_valued"], 1)
        self.assertEqual(r["license"]["kind"], "MIT")
        self.assertIn("## labels", wands.render_report(r))



def _cfg(**data_overrides) -> Config:
    """測試用設定（config.toml），可覆寫 [data] 的鍵；`grade_map=` 覆寫 [eval] grade_map。"""
    base = test_config()
    d = copy.deepcopy(base.data)
    if "grade_map" in data_overrides:
        d["eval"]["grade_map"] = data_overrides.pop("grade_map")
    d["data"].update(data_overrides)
    return Config(d, base.root)


def _labels(rows: list[tuple[str, str, str, str]]):
    return pd.DataFrame(rows, columns=["id", "query_id", "product_id", "label"])


GRADES = {"Exact": 2, "Partial": 1, "Irrelevant": 0}


class FixtureEndToEndTest(unittest.TestCase):
    """fixtures/raw → build → 與 fixtures/processed 逐位元組相同（三個檔案）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_build_matches_processed_fixture(self) -> None:
        summary = wands.build(_cfg(), fixture_path("raw"), self.out)
        for name in (wands.QUERIES_FILE, wands.CORPUS_FILE, wands.QRELS_FILE):
            with self.subTest(file=name):
                self.assertEqual((self.out / name).read_bytes(),
                                 fixture_path("processed", name).read_bytes())
        self.assertEqual(summary["queries"], 4)
        self.assertEqual(summary["documents"], 10)
        self.assertEqual(summary["features"], {"pairs": 27, "dropped": 4, "attr_only": 5})
        self.assertEqual(summary["qrels"], {"labels": 15, "pairs": 13, "duplicate_pairs": 2,
                                            "conflicting_pairs": 1})

    def test_only_builds_one_file(self) -> None:
        summary = wands.build(_cfg(), fixture_path("raw"), self.out, only="queries")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [wands.QUERIES_FILE])
        self.assertEqual(list(summary), ["queries"])

    def test_cli_build(self) -> None:
        import argparse
        parser = argparse.ArgumentParser()
        wands.add_arguments(parser)
        args = parser.parse_args(["build", "--raw-dir", str(fixture_path("raw")),
                                  "--out-dir", str(self.out), "--only", "qrels"])
        with unittest.mock.patch("sys.stdout"):
            self.assertEqual(wands.run(args), 0)
        self.assertEqual((self.out / wands.QRELS_FILE).read_bytes(),
                         fixture_path("processed", wands.QRELS_FILE).read_bytes())


class QueriesTest(unittest.TestCase):
    """T01-03 queries.tsv。"""

    def test_fixture_queries(self) -> None:
        qs = wands.build_queries(wands.read_raw(fixture_path("raw", "query.csv")))
        self.assertEqual([q["qid"] for q in qs], ["0", "3", "7", "12"])  # 不連續、字串、原始順序
        self.assertEqual(qs[3], {"qid": "12", "query": "wall clock", "query_class": ""})

    def test_ids_stay_strings(self) -> None:
        df = pd.DataFrame([["007", "a", ""], ["7", "b", "C"]], columns=["query_id", "query", "query_class"])
        self.assertEqual([q["qid"] for q in wands.build_queries(df)], ["007", "7"])

    def test_csv_quoting_is_undone(self) -> None:
        # WANDS query 391：`"writing desk 48"""` → `writing desk 48"`
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "query.csv"
            path.write_text('query_id\tquery\tquery_class\n391\t"writing desk 48"""\tDesks\n', encoding="utf-8")
            self.assertEqual(wands.build_queries(wands.read_raw(path))[0]["query"], 'writing desk 48"')

    def test_rejects_tab_and_duplicate(self) -> None:
        cols = ["query_id", "query", "query_class"]
        with self.assertRaises(ValueError):
            wands.build_queries(pd.DataFrame([["1", "a\tb", ""]], columns=cols))
        with self.assertRaises(ValueError):
            wands.build_queries(pd.DataFrame([["1", "a", ""], ["1", "b", ""]], columns=cols))

    def test_round_trip(self) -> None:
        qs = [{"qid": "5", "query": "red sofa", "query_class": ""}]
        with tempfile.TemporaryDirectory() as tmp:
            path = wands.write_queries(qs, Path(tmp) / "q.tsv")
            self.assertEqual(wands.read_queries(path), qs)


class FeaturesTest(unittest.TestCase):
    """T01-02 features 規則（D-09）。"""

    def f(self, s: str, drop=("no",), attr_only=("yes",)) -> str:
        return wands.filter_features(s, drop, attr_only)[0]

    def test_both_colon_styles(self) -> None:
        self.assertEqual(self.f("width:30|color : red"), "width:30|color : red")  # 原文保留
        self.assertEqual(self.f("a:no|b : no"), "")
        self.assertEqual(self.f("a:yes|b : yes"), "a|b")

    def test_multiple_colons(self) -> None:
        self.assertEqual(self.f("timedisplay : analog : numerical"), "timedisplay : analog : numerical")
        self.assertEqual(self.f("a : b : no"), "a : b : no")  # value 是 `b : no`，不是 no

    def test_empty_attribute(self) -> None:
        self.assertEqual(self.f(" : no|x : 1"), "x : 1")
        self.assertEqual(self.f(" : yes|x : 1"), "x : 1")
        self.assertEqual(self.f(" : red"), ": red")
        self.assertEqual(self.f(" : "), ":")

    def test_empty_value_and_no_colon(self) -> None:
        self.assertEqual(self.f("width :|warranty text without colon"),
                         "width :|warranty text without colon")

    def test_counts(self) -> None:
        s, c = wands.filter_features("a : no| : yes|b : yes|c : 1", ["no"], ["yes"])
        self.assertEqual((s, c), ("b|c : 1", {"pairs": 4, "dropped": 2, "attr_only": 1}))
        self.assertEqual(wands.filter_features("", ["no"], ["yes"]),
                         ("", {"pairs": 0, "dropped": 0, "attr_only": 0}))

    def test_rule_lists_are_config(self) -> None:
        raw = "color : red|reclining : no|removable : yes| : no"
        self.assertEqual(self.f(raw, drop=(), attr_only=()), raw.replace("| : no", "|: no"))
        self.assertEqual(self.f(raw, drop=("no", "yes"), attr_only=()), "color : red")

    def test_config_changes_corpus(self) -> None:
        df = wands.read_raw(fixture_path("raw", "product.csv"))
        docs, _ = wands.build_corpus(df, [], [])
        raw = {r["product_id"]: r["product_features"] for r in df.to_dict(orient="records")}
        self.assertEqual(docs[0]["features"], raw["3"])  # 不篩選時原樣進 corpus


class CorpusTest(unittest.TestCase):
    """T01-02 corpus（保留原文、class 多值、category 層級）。"""

    def test_category_levels(self) -> None:
        self.assertEqual(wands.category_levels("Furniture / Living Room Furniture / A/V Component Shelving"),
                         ["Furniture", "Living Room Furniture", "A/V Component Shelving"])
        self.assertEqual(wands.category_levels("Clips/Clamps"), ["Clips/Clamps"])
        self.assertEqual(wands.category_levels(""), [])

    def test_fields_keep_original_text(self) -> None:
        docs, _ = wands.build_corpus(wands.read_raw(fixture_path("raw", "product.csv")), ["no"], ["yes"])
        by_id = {d["id"]: d for d in docs}
        self.assertEqual(by_id["3"]["class"], "Sofas|Sectionals")     # 多值全部保留
        self.assertEqual(by_id["7"]["category"], "Furniture / Living Room Furniture / A/V Component Shelving")
        self.assertEqual(by_id["41"]["description"], "feature : 100 % brand new . colour : gray , navy .")
        self.assertEqual(by_id["10"]["class"], "")                    # 缺值 → 空字串
        self.assertEqual(list(by_id["10"]), ["id", "name", "class", "category", "description",
                                             "features", "contents"])

    def test_duplicate_product_id_rejected(self) -> None:
        df = wands.read_raw(fixture_path("raw", "product.csv"))
        with self.assertRaises(ValueError):
            wands.build_corpus(pd.concat([df, df.head(1)]), ["no"], ["yes"])


class QrelsTest(unittest.TestCase):
    """T01-03 qrels：機械式映射、去重（D-23）、排序。"""

    def build(self, rule: str = "max", grade_map=GRADES):
        label = wands.read_raw(fixture_path("raw", "label.csv"))
        rows, _ = wands.build_qrels(label, ["0", "3", "7", "12"], grade_map, rule)
        return {(q, d): g for q, d, g in rows}

    def test_fixture_duplicates_by_rule(self) -> None:
        for rule, expected_3_56 in [("max", 2), ("last", 1), ("majority", 2)]:
            with self.subTest(rule=rule):
                got = self.build(rule)
                self.assertEqual(got[("0", "12")], 1)          # Partial、Partial
                self.assertEqual(got[("3", "56")], expected_3_56)  # Exact、Partial
                self.assertEqual(len(got), 13)

    def test_majority_and_tie(self) -> None:
        label = _labels([("1", "0", "5", "Exact"), ("2", "0", "5", "Partial"), ("3", "0", "5", "Partial"),
                         ("4", "0", "6", "Irrelevant"), ("5", "0", "6", "Exact")])
        rows, stats = wands.build_qrels(label, ["0"], GRADES, "majority")
        self.assertEqual(rows, [("0", "5", 1), ("0", "6", 2)])
        self.assertEqual(stats["conflicting_pairs"], 2)

    def test_last_uses_numeric_label_id(self) -> None:
        label = _labels([("10", "0", "5", "Partial"), ("9", "0", "5", "Exact")])
        self.assertEqual(wands.build_qrels(label, ["0"], GRADES, "last")[0], [("0", "5", 1)])

    def test_grade_map_from_config(self) -> None:
        got = self.build(grade_map={"Exact": 3, "Partial": 1, "Irrelevant": 0})
        self.assertEqual(got[("0", "3")], 3)
        self.assertEqual(got[("0", "41")], 1)

    def test_order_query_file_then_docid_string(self) -> None:
        label = wands.read_raw(fixture_path("raw", "label.csv"))
        rows, _ = wands.build_qrels(label, ["0", "3", "7", "12"], GRADES, "max")
        self.assertEqual([d for q, d, _ in rows if q == "0"], ["10", "12", "25", "3", "41"])
        self.assertEqual(list(dict.fromkeys(q for q, _, _ in rows)), ["0", "3", "7", "12"])

    def test_query_without_relevant_is_kept(self) -> None:
        label = _labels([("1", "366", "9", "Irrelevant")])
        self.assertEqual(wands.build_qrels(label, ["366"], GRADES, "max")[0], [("366", "9", 0)])

    def test_errors(self) -> None:
        with self.assertRaises(ValueError):
            wands.build_qrels(_labels([("1", "0", "5", "Great")]), ["0"], GRADES, "max")
        with self.assertRaises(ValueError):
            wands.build_qrels(_labels([("1", "99", "5", "Exact")]), ["0"], GRADES, "max")
        with self.assertRaises(ValueError):
            wands.build_qrels(_labels([("1", "0", "5", "Exact")]), ["0"], GRADES, "first")


class ValidateTest(unittest.TestCase):
    """T01-04 驗證器：fixture 正例與各個反例。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name) / "processed"
        shutil.copytree(fixture_path("processed"), self.dir)
        self.exp = Path(self._tmp.name) / "expansions"
        shutil.copytree(fixture_path("expansions"), self.exp)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_validate(self):
        res = wands.validate(self.dir, GRADES, 1, self.exp)
        return {lvl for lvl, _, _ in res}, [r for r in res if r[0] != wands.PASS]

    def test_fixture_passes(self) -> None:
        levels, bad = self.run_validate()
        self.assertEqual(levels, {wands.PASS}, bad)

    def test_missing_expansion_dir_is_skipped(self) -> None:
        res = wands.validate(self.dir, GRADES, 1, self.dir / "nope")
        self.assertIn("略過", res[-1][2])

    def _append(self, name: str, text: str) -> None:
        with (self.dir / name).open("a", encoding="utf-8") as fh:
            fh.write(text)

    def test_duplicate_doc_id_fails(self) -> None:
        first = (self.dir / wands.CORPUS_FILE).read_text(encoding="utf-8").splitlines()[0]
        self._append(wands.CORPUS_FILE, first + "\n")
        levels, bad = self.run_validate()
        self.assertIn(wands.FAIL, levels)
        self.assertTrue(any("id 唯一" in n for _, n, _ in bad))

    def test_docid_not_in_corpus_fails(self) -> None:
        self._append(wands.QRELS_FILE, "0 0 999 1\n")
        _, bad = self.run_validate()
        self.assertEqual([(l, n) for l, n, _ in bad], [(wands.FAIL, "qrels: docid 在 corpus 中")])

    def test_expansion_null_qid_fails(self) -> None:
        with (self.exp / "llm__fixture.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"qid": None, "query": "x"}) + "\n")
        _, bad = self.run_validate()
        self.assertEqual(bad[0][0], wands.FAIL)
        self.assertIn("qid 為 null", bad[0][2])

    def test_query_without_relevant_only_warns(self) -> None:
        self._append(wands.QUERIES_FILE, "366\tdrudge report\t\n")
        self._append(wands.QRELS_FILE, "366 0 10 0\n")
        levels, bad = self.run_validate()
        self.assertNotIn(wands.FAIL, levels)
        self.assertEqual([(l, d) for l, _, d in bad], [(wands.WARN, "qid 366（drudge report）")])

    def test_broken_contents_fails(self) -> None:
        docs = wands.read_corpus(self.dir / wands.CORPUS_FILE)
        docs[0]["contents"] = "x"
        wands.write_corpus(docs, self.dir / wands.CORPUS_FILE)
        _, bad = self.run_validate()
        self.assertEqual(bad[0][:2], (wands.FAIL, "corpus: contents = 五個欄位串接"))


class StatsTest(unittest.TestCase):
    """T01-04 統計 CSV（fixture 上可產出）。"""

    def test_fixture_stats(self) -> None:
        rows = wands.stats_rows(fixture_path("processed"), 1)
        dist = {}
        for name, value, count in rows:
            dist.setdefault(name, {})[value] = count
        self.assertEqual(dist["query_length"], {2: 4})
        self.assertEqual(dist["relevant_per_query"], {1: 1, 2: 2, 4: 1})
        self.assertEqual(sum(dist["field_length:contents"].values()), 10)
        self.assertEqual(dist["field_length:description"][0], 3)  # 10、25、56 沒有 description
        self.assertEqual(set(dist), {"query_length", "relevant_per_query",
                                     *(f"field_length:{f}" for f in
                                       ("name", "class", "category", "description", "features", "contents"))})
        with tempfile.TemporaryDirectory() as tmp:
            path = wands.write_stats(rows, Path(tmp) / "s.csv")
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "statistic,value,count")
            self.assertEqual(len(lines), len(rows) + 1)


if __name__ == "__main__":
    unittest.main()
