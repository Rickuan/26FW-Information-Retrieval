"""`qe_ir/data.py` 單元測試：schema 探查的各項檢查（以暫存的極小 CSV，不需要 WANDS）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from qe_ir import data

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
        self.assertTrue(data.is_lfs_pointer(ptr))
        self.assertFalse(data.is_lfs_pointer(self.raw / "product.csv"))

    def test_encoding_and_delimiter(self) -> None:
        enc = data.detect_encoding(self.raw / "product.csv")
        self.assertTrue(enc["utf8_ok"])
        self.assertFalse(enc["bom"])
        self.assertEqual(data.detect_delimiter(self.raw / "query.csv"), "\t")
        bad = self.raw / "bad.csv"
        bad.write_bytes(b"a\tb\n\xff\xfe\n")
        self.assertFalse(data.detect_encoding(bad)["utf8_ok"])

    def test_normalize_column(self) -> None:
        self.assertEqual(data.normalize_column("category hierarchy"), "category_hierarchy")
        self.assertEqual(data.normalize_column(" product_id "), "product_id")

    def test_features(self) -> None:
        f = data.inspect_features(pd.Series(["color : red|width:30| : no", "a:b:c|oops"]))
        self.assertEqual(f["pairs_total"], 5)
        self.assertEqual(f["pairs_tight_colon"], 2)       # width:30、a:b:c
        self.assertEqual(f["pairs_spaced_colon"], 2)      # color : red、 : no
        self.assertEqual(f["pairs_with_empty_attribute"], 1)
        self.assertEqual(f["pairs_with_multiple_colons"], 1)
        self.assertEqual(f["pairs_without_colon"], 1)
        self.assertEqual(f["pairs_yes_no_value"], 1)

    def test_category_splits_on_spaced_slash(self) -> None:
        c = data.inspect_category(pd.Series(["Furniture / Living Room / A/V Shelving"]))
        self.assertEqual(c["depth_distribution"], {3: 1})
        self.assertEqual(c["level_names_containing_slash"], ["A/V Shelving"])

    def test_inspect_raw(self) -> None:
        r = data.inspect_raw(self.raw, self.license, n_samples=1)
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
        self.assertIn("## labels", data.render_report(r))


if __name__ == "__main__":
    unittest.main()
