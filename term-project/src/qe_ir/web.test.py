"""`qe_ir/web.py` 測試（T03）：設定檢查、查詢服務、`demo` 子命令、Streamlit 頁面（AppTest，fixture + stub 引擎）。"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

from qe_ir import web
from qe_ir.config import ConfigError
from qe_ir.testing import load_qrels, load_queries

STUB = {"engine": "stub"}


def stub_config(**overrides):
    """config.toml（不讀本機覆寫）+ stub 引擎 + 指定的 `[demo]` 覆寫。"""
    return web.demo_config({**STUB, **overrides}, use_local=False)


class SettingsTest(unittest.TestCase):
    def test_repo_defaults(self) -> None:
        s = web.load_settings(web.demo_config(use_local=False))
        self.assertEqual(s.columns, ("bm25", "bm25f_b", "rocchio", "llm"))
        self.assertEqual((s.engine, s.top_k), ("index", 10))

    def test_invalid_values(self) -> None:
        bad = [{"engine": "lucene"}, {"columns": []}, {"columns": ["bm25", "bm99"]},
               {"columns": ["bm25", "bm25"]}, {"columns": "bm25"}, {"top_k": 0}, {"top_k": True}]
        for override in bad:
            with self.subTest(override=override), self.assertRaises(ConfigError):
                web.load_settings(stub_config(**override))

    def test_normalize_query(self) -> None:
        self.assertEqual(web.normalize_query("  Red   SOFA "), "red sofa")


class SearchServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.service = web.SearchService.from_config(stub_config())

    def test_loads_fixture_data(self) -> None:
        self.assertEqual(self.service.queries, load_queries())
        self.assertEqual(self.service.qrels, load_qrels())
        self.assertEqual(len(self.service.engine.docids()), 10)

    def test_resolve_qid(self) -> None:
        self.assertEqual(self.service.resolve_qid("red sofa"), "0")
        self.assertEqual(self.service.resolve_qid("  Red  Sofa "), "0")
        self.assertIsNone(self.service.resolve_qid("red sofas"))
        self.assertIsNone(self.service.resolve_qid(""))


class RunCommandTest(unittest.TestCase):
    def setUp(self) -> None:
        stderr = contextlib.redirect_stderr(io.StringIO())  # run() 的提示訊息不印到測試輸出
        stderr.__enter__()
        self.addCleanup(stderr.__exit__, None, None, None)

    def test_launches_streamlit_with_port(self) -> None:
        with mock.patch.object(web.subprocess, "call", return_value=0) as call:
            self.assertEqual(web.run(argparse.Namespace(port=9001)), 0)
        cmd = call.call_args.args[0]
        self.assertEqual(cmd[1:4], ["-m", "streamlit", "run"])
        self.assertEqual(Path(cmd[4]), Path(web.__file__).resolve())
        self.assertIn("9001", cmd)
        self.assertEqual(cmd[cmd.index("--browser.gatherUsageStats") + 1], "false")
        self.assertEqual(cmd[cmd.index("--server.address") + 1], "localhost")

    def test_missing_streamlit(self) -> None:
        with mock.patch.object(web.importlib.util, "find_spec", return_value=None), \
                mock.patch.object(web.subprocess, "call") as call:
            self.assertEqual(web.run(argparse.Namespace(port=None)), 1)
        call.assert_not_called()

    def test_invalid_config_stops_before_launch(self) -> None:
        with mock.patch.object(web, "demo_config", return_value=stub_config(columns=["bm99"])), \
                mock.patch.object(web.subprocess, "call") as call:
            self.assertEqual(web.run(argparse.Namespace(port=None)), 2)
        call.assert_not_called()


def _page(src: str, overrides: dict) -> None:
    """AppTest 執行的腳本本體（必須自帶匯入）。"""
    import sys

    sys.path.insert(0, src)
    from qe_ir import web

    web.app(overrides, use_local=False)


class PageTest(unittest.TestCase):
    """AppTest smoke：fixture + stub 引擎。"""

    @classmethod
    def setUpClass(cls) -> None:
        from streamlit import logger

        logger.set_log_level("error")  # bare mode 的 ScriptRunContext 警告

    def page(self, **overrides):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_page, args=(str(SRC), {**STUB, **overrides}), default_timeout=60)
        return at.run()

    def search(self, at, text: str):
        at.text_input(key="query_text").input(text)
        return at.button[0].click().run()

    def test_initial_page_has_form_only(self) -> None:
        at = self.page()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.text_input), 1)
        self.assertEqual(len(at.columns), 0)

    def test_columns_follow_config(self) -> None:
        at = self.search(self.page(), "red sofa")
        self.assertFalse(at.exception)
        self.assertEqual([h.value for h in at.subheader], ["BM25", "BM25F-b", "Rocchio", "LLM"])
        self.assertIn("qid 0", at.caption[0].value)

        at = self.search(self.page(columns=["bm25", "llm", "vsm"]), "chair")
        self.assertEqual([h.value for h in at.subheader], ["BM25", "LLM", "VSM"])
        self.assertIn("自由輸入", at.caption[0].value)

    def test_empty_query_warns(self) -> None:
        at = self.search(self.page(), "   ")
        self.assertEqual(len(at.warning), 1)
        self.assertEqual(len(at.subheader), 0)


if __name__ == "__main__":
    unittest.main()
