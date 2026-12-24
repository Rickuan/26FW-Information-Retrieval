"""`qe_ir/engine/analyze.py` 測試（T02-01，D-10）：每條規則、真實資料實例與反例、版本 hash、停用詞載入。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.engine import analyze as an
from qe_ir.core import api
from qe_ir.core.testing import load_corpus, test_config

FIXED_STOPWORDS = frozenset({"a", "the", "of", "in", "and", "with", "by", "s", "d", "for"})


def _analyzer(**settings) -> an.Analyzer:
    """停用詞固定為小清單，測試不依賴 nltk 資料（stopwords="nltk-english" 時才會呼叫 loader）。"""
    return an.Analyzer(settings, stopword_loader=lambda: FIXED_STOPWORDS)


class RuleTest(unittest.TestCase):
    """規則逐條；以 stemming=False 檢查斷詞本身。"""

    def setUp(self) -> None:
        self.a = _analyzer(stemming=False)

    def check(self, cases: dict[str, list[str]]) -> None:
        for text, want in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.a(text), want)

    def test_normalize_case_accents_quotes(self) -> None:
        self.check({
            "Wall Décor": ["wall", "decor"],
            "CAFÉ Naïve": ["cafe", "naive"],
            "‘quoted’ “words”": ["quoted", "words"],
        })

    def test_inch(self) -> None:
        self.check({
            "oversized 24 '' wall clock": ["oversized", "24", "inch", "wall", "clock"],
            "65.5 '' h x 40 '' w": ["65.5", "inch", "h", "x", "40", "inch", "w"],
            'fawkes 36" blue vanity': ["fawkes", "36", "inch", "blue", "vanity"],
            'Counter (24"-27") Bar Stools': ["counter", "24", "inch", "27", "inch", "bar", "stools"],
            "31.25 ” l": ["31.25", "inch", "l"],
            "66 ’ ’ high": ["66", "inch", "high"],
            "bar stool 24 inches height": ["bar", "stool", "24", "inch", "height"],
            "48 inch bathroom vanity": ["48", "inch", "bathroom", "vanity"],
            "3 1/2 inch drawer pull": ["3", "1/2", "inch", "drawer", "pull"],
            "90 Inch Curtains": ["90", "inch", "curtains"],
        })

    def test_number_in(self) -> None:
        self.check({
            "48 in entry table": ["48", "inch", "entry", "table"],
            "36 in . x 15 in .": ["36", "inch", "x", "15", "inch"],
            "width : 10 1/2 in.product details": ["width", "10", "1/2", "inch", "product", "details"],
            "24in . high": ["24", "inch", "high"],
            # 反例：in 後面接數字 → 不轉換，in 是停用詞
            "3 in 1 crib": ["3", "1", "crib"],
            "available in white": ["available", "white"],
        })

    def test_foot(self) -> None:
        self.check({
            "5' x 8' Area Rugs": ["5", "foot", "x", "8", "foot", "area", "rugs"],
            "rugsize : runner 2 ' 6 '' x 12'": ["rugsize", "runner", "2", "foot", "6", "inch", "x", "12", "foot"],
            "9'10 '' x 12'10 ''": ["9", "foot", "10", "inch", "x", "12", "foot", "10", "inch"],
            "12 ft. w x 10 ft. d": ["12", "foot", "w", "x", "10", "foot"],
            "the cord is 6 feet long": ["cord", "is", "6", "foot", "long"],
            "6 foot indoor smart tree": ["6", "foot", "indoor", "smart", "tree"],
            "8 ’ wide": ["8", "foot", "wide"],
            # 反例：所有格不是英尺
            "home 's style": ["home", "style"],
            "10 's of thousands": ["10", "thousands"],
            "Kids' Playhouses": ["kids", "playhouses"],
            # 單位詞不論前面有沒有數字都正規化（規則 5）
            "lbs./cu . ft.": ["lbs", "cu", "foot"],
            "adjustable feet": ["adjustable", "foot"],
            "sizes in inches": ["sizes", "inch"],
        })

    def test_all_unit_spellings_normalize_to_one_word(self) -> None:
        """英寸、英尺的每種寫法都得到同一個詞；stemming 開或關都一樣（query `6 feet` 要對得到文件的 `6 foot`）。"""
        spellings = {
            "foot": ["6 feet", "6 foot", "6 ft", "6 ft.", "6ft", "6'", "6 '", "6 ’", "6 ′"],
            "inch": ["6 inches", "6 inch", "6 in.", "6 in", "6in", '6"', "6 ''", "6 ”", "6 ″", "6 ’ ’"],
        }
        for stemming in (True, False):
            a = _analyzer(stemming=stemming)
            for unit, texts in spellings.items():
                for text in texts:
                    with self.subTest(stemming=stemming, text=text):
                        self.assertEqual(a(text), ["6", unit])

    def test_glued_units(self) -> None:
        self.check({
            "carpet 5x6": ["carpet", "5", "x", "6"],
            "blk 18x18 seat cushions": ["blk", "18", "x", "18", "seat", "cushions"],
            "10x15x20": ["10", "x", "15", "x", "20"],
            "7qt slow cooker": ["7", "qt", "slow", "cooker"],
            "12v dirt bike": ["12", "v", "dirt", "bike"],
            "3.9cm": ["3.9", "cm"],
            "3 × 9.84": ["3", "x", "9.84"],
            # d、m 是 nltk 停用詞，不拆（拆開會被當停用詞丟掉）
            "led strip 2x5m": ["led", "strip", "2", "x", "5m"],
            # 反例：型號不拆
            "e12/candelabra": ["e12", "candelabra"],
            "ines shag rug w003096809": ["ines", "shag", "rug", "w003096809"],
            "kpf 2820 sfs": ["kpf", "2820", "sfs"],
        })

    def test_tokens_and_separators(self) -> None:
        self.check({
            "zachary 72.5": ["zachary", "72.5"],
            "3/4 size mattress": ["3/4", "size", "mattress"],
            "wisdom stone river 3-3/4": ["wisdom", "stone", "river", "3", "3/4"],
            "mid-century beige/black": ["mid", "century", "beige", "black"],
            "Sofas|Sectionals": ["sofas", "sectionals"],
            "color : red|material:wood": ["color", "red", "material", "wood"],
            "snake_case": ["snake", "case"],
            "7½ inches": ["7", "1/2", "inch"],
            "": [],
            "   ,,, ''": [],
        })

    def test_units_can_be_disabled(self) -> None:
        a = _analyzer(stemming=False, units=False)
        self.assertEqual(a('36" vanity 7qt'), ["36", "vanity", "7qt"])
        self.assertEqual(a("6 feet 2 inches"), ["6", "feet", "2", "inches"])

    def test_rules_never_cross_newline(self) -> None:
        """contents = 五欄以 \\n 串接；任何規則都不能跨欄位作用（契約測試 test_contents_is_sum_of_fields）。"""
        a = _analyzer()
        pairs = [("size 48", "'' wide"), ("48", "in entry"), ("table 48 in", "2 pack"), ("5", "' x 8"),
                 ("12", "ft. long"), ("18x", "18"), ("7", "qt")]
        for left, right in pairs:
            with self.subTest(left=left, right=right):
                self.assertEqual(a(left + "\n" + right), a(left) + a(right))

    def test_contents_equals_fields_on_fixture(self) -> None:
        a = an.analyzer_from_config(test_config())
        for doc in load_corpus():
            self.assertEqual(sorted(a(doc["contents"])), sorted(t for f in api.FIELDS for t in a(doc[f])))


class PipelineTest(unittest.TestCase):
    def test_stopwords_then_stem(self) -> None:
        a = _analyzer()
        # 停用詞比對未 stem 的 token；in 先被轉成 inch
        self.assertEqual(a("Red Velvet Sofas with the 48 in legs"), ["red", "velvet", "sofa", "48", "inch", "leg"])
        self.assertEqual(a("fawkes 36\" blue vanity"), ["fawk", "36", "inch", "blue", "vaniti"])

    def test_stemming_toggle(self) -> None:
        self.assertEqual(_analyzer(stemming=True)("cushions"), ["cushion"])
        self.assertEqual(_analyzer(stemming=False)("cushions"), ["cushions"])

    def test_no_stopwords(self) -> None:
        loader = mock.Mock(side_effect=AssertionError("不應載入停用詞"))
        a = an.Analyzer({"stopwords": "none", "stemming": False}, stopword_loader=loader)
        self.assertEqual(a("the table"), ["the", "table"])

    def test_real_config_uses_nltk_english(self) -> None:
        a = an.analyzer_from_config(test_config())
        self.assertIn("the", a.stopwords)
        self.assertIn("in", a.stopwords)
        self.assertEqual(a("A Table in the Hall"), ["tabl", "hall"])

    def test_invalid_settings(self) -> None:
        for bad in ({"stemming": "yes"}, {"stopwords": "spacy"}, {"units": 1}, {"lowercase": True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _analyzer(**bad)


class VersionTest(unittest.TestCase):
    def test_same_settings_same_hash(self) -> None:
        self.assertEqual(_analyzer().version, _analyzer().version)
        self.assertEqual(_analyzer().version, _analyzer(stemming=True, units=True).version)  # 預設值
        self.assertTrue(_analyzer().version.startswith(f"a{an.RULES_VERSION}-"))

    def test_different_settings_different_hash(self) -> None:
        versions = {
            _analyzer().version,
            _analyzer(stemming=False).version,
            _analyzer(units=False).version,
            an.Analyzer({"stopwords": "none"}).version,
            an.Analyzer({}, stopword_loader=lambda: FIXED_STOPWORDS | {"x"}).version,  # 停用詞清單不同
        }
        self.assertEqual(len(versions), 5)

    def test_rules_version_changes_hash(self) -> None:
        before = _analyzer().version
        with mock.patch.object(an, "RULES_VERSION", an.RULES_VERSION + 1):
            self.assertNotEqual(_analyzer().version, before)

    def test_api_delegates_to_analyze(self) -> None:
        self.assertEqual(api.analyze("Red Sofas"), an.analyze("Red Sofas"))
        self.assertEqual(api.analyzer_ver(), an.analyzer_ver())
        self.assertEqual(api.analyze("Red Sofas"), ["red", "sofa"])


class StopwordLoadingTest(unittest.TestCase):
    def test_loads_directly(self) -> None:
        download = mock.Mock()
        self.assertEqual(an.load_stopwords(lambda: ["a", "the"], download), frozenset({"a", "the"}))
        download.assert_not_called()

    def test_downloads_once_on_lookup_error(self) -> None:
        calls = iter([LookupError("missing"), ["a", "the"]])

        def loader():
            item = next(calls)
            if isinstance(item, Exception):
                raise item
            return item

        download = mock.Mock(return_value=True)
        self.assertEqual(an.load_stopwords(loader, download), frozenset({"a", "the"}))
        download.assert_called_once()

    def test_offline_raises_with_hint(self) -> None:
        def loader():
            raise LookupError("missing")

        for download in (mock.Mock(return_value=False), mock.Mock(side_effect=OSError("offline"))):
            with self.subTest(download=download), self.assertRaisesRegex(RuntimeError, "nltk.downloader stopwords"):
                an.load_stopwords(loader, download)


class AnalyzerCacheTest(unittest.TestCase):
    """analyzer 依實際設定快取；`analyze()` 不再深拷貝整份 config。"""

    def test_same_settings_reuse_analyzer(self) -> None:
        a = an.analyzer_for_settings({})
        self.assertIs(a, an.analyzer_for_settings(dict(an.DEFAULT_SETTINGS)))  # {} 與明寫預設值相同
        self.assertIs(a, an.analyzer_for_settings({"stemming": an.DEFAULT_SETTINGS["stemming"]}))
        self.assertIs(an.analyzer_from_config(test_config()), an.analyzer_from_config(test_config()))

    def test_different_settings_get_different_analyzer(self) -> None:
        on = an.analyzer_for_settings({"stemming": True})
        off = an.analyzer_for_settings({"stemming": False})
        self.assertIsNot(on, off)
        self.assertNotEqual(on.version, off.version)
        self.assertEqual(off.analyze("chairs"), ["chairs"])
        self.assertEqual(on.analyze("chairs"), ["chair"])
        nounits = an.analyzer_for_settings({"units": False})
        self.assertNotEqual(nounits.version, an.analyzer_for_settings({}).version)

    def test_grid_stemming_override_gets_matching_analyzer(self) -> None:
        from qe_ir.experiments import runs

        ecfg = runs.experiment_config(test_config(), {"run_name": "fixture__bm25__none__nostem", "model": "bm25",
                                                      "stemming": False})
        self.assertIs(an.analyzer_from_config(ecfg), an.analyzer_for_settings({"stemming": False,
                                                                                "stopwords": "nltk-english"}))
        self.assertNotEqual(an.analyzer_from_config(ecfg).version, an.analyzer_from_config(test_config()).version)

    def test_default_path_does_not_deepcopy_config(self) -> None:
        from qe_ir.core import config as cm

        want = an.analyzer_for_settings(cm.get_config().data.get("analyze", {}))
        with mock.patch("qe_ir.core.config.get_config", side_effect=AssertionError("analyze() 不應呼叫 get_config()")), \
                mock.patch("copy.deepcopy", side_effect=AssertionError("analyze() 不應深拷貝")):
            self.assertIs(an.analyzer_from_config(), want)
            self.assertEqual(an.analyze("Red Chairs"), want.analyze("Red Chairs"))
            self.assertEqual(an.analyzer_ver(), want.version)

    def test_mutating_config_copy_does_not_change_default_analyzer(self) -> None:
        from qe_ir.core import config as cm

        before = an.analyzer_ver()
        cfg = cm.get_config()
        cfg.data["analyze"]["stemming"] = not cfg.data["analyze"].get("stemming", True)
        self.assertEqual(an.analyzer_ver(), before)
        self.assertNotEqual(an.analyzer_from_config(cfg).version, before)  # 傳入的 cfg 才會生效


if __name__ == "__main__":
    unittest.main()
