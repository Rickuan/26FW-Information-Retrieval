"""`qe_ir/demo/web.py` 測試（T03）：設定檢查、查詢服務、`demo` 子命令、Streamlit 頁面（AppTest，fixture + stub 引擎）。"""

from __future__ import annotations

import argparse
import contextlib
from collections import Counter
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SRC))

from qe_ir.core import api

from qe_ir.demo import web
from qe_ir.core.config import ConfigError
from qe_ir.core.testing import load_qrels, load_queries

# 測試一律把 demo 快取寫到暫存目錄（含 llm_demo 層），不碰 output/cache/
_TMP = tempfile.TemporaryDirectory()
STUB = {"engine": "stub", "llm_demo_cache_dir": str(Path(_TMP.name) / "llm_demo"),
        # 測試不依 config.toml 的 J2 設定（output/ 擴展檔不進版控）：固定用 fixture 與暫代品
        "qe_impl": "fake", "rocchio_expansion": "fixtures/expansions/rocchio__fixture.jsonl", "rm3_expansion": "fixtures/expansions/rm3__fixture.jsonl", "llm_expansion": "fixtures/expansions/llm__fixture.jsonl",
        # 本檔測即時路徑（含失敗標記），各測試共用同一個 demo 快取 → 關閉重複使用；重複使用另見 qe_adapter.test.py
        "llm_reuse_cache": False,
        # config.toml 預設 llm = "live"；測試一律明確使用 Mock LLM，不呼叫 API
        "llm": "mock"}


def stub_config(**overrides):
    """config.toml（不讀本機覆寫）+ stub 引擎 + 指定的 `[demo]` 覆寫。"""
    return web.demo_config({**STUB, **overrides}, use_local=False)


class _NoRealLLMClient:
    """測試防護：測試一律使用 Mock，任何路徑建立 B 的真實 client（OpenAICompatClient）都直接失敗，絕不呼叫 API。"""

    def __init__(self, *args, **kwargs) -> None:
        raise AssertionError("測試不得建立真實的 LLM client")


_GUARD = mock.patch("qe_ir.expansion.llm.OpenAICompatClient", _NoRealLLMClient)


def setUpModule() -> None:
    _GUARD.start()


def tearDownModule() -> None:
    _GUARD.stop()


class SettingsTest(unittest.TestCase):
    def test_repo_defaults(self) -> None:
        s = web.load_settings(web.demo_config(use_local=False))
        self.assertEqual(s.columns, (("bm25", "bm25f_b"), ("rocchio", "rm3"), ("llm",)))
        self.assertEqual(s.names, ("bm25", "bm25f_b", "rocchio", "rm3", "llm"))
        self.assertEqual((s.engine, s.top_k), ("index", 10))

    def test_invalid_values(self) -> None:
        bad = [{"engine": "lucene"}, {"columns": []}, {"columns": ["bm25", "bm99"]},
               {"columns": ["bm25", "bm25"]}, {"columns": "bm25"}, {"top_k": 0}, {"top_k": True},
               {"columns": [["bm25", "bm25f_b"], "bm25"]},      # 欄內與其他欄重複
               {"columns": [["bm25", "rocchio"], "llm"]},      # 同一欄只能放同一類（排序模型／PRF）
               {"columns": [["rm3", "bm25f_b"], "llm"]},
               {"columns": ["bm25", ["rocchio", "llm"]]},      # llm 只能單獨一欄
               {"columns": [["llm", "rm3"]]},
               {"columns": ["bm25", ["rocchio", "rm3"], "rm3"]},  # 欄內與其他欄重複
               {"columns": [[], "llm"]}, {"columns": [["bm25", 3]]}]
        for override in bad:
            with self.subTest(override=override), self.assertRaises(ConfigError):
                web.load_settings(stub_config(**override))

    def test_prf_column_can_switch(self) -> None:
        s = web.load_settings(stub_config(columns=["bm25", ["rm3", "rocchio"], "llm"]))
        self.assertEqual(s.columns, (("bm25",), ("rm3", "rocchio"), ("llm",)))
        self.assertEqual([web.column_kind(n) for n in ("vsm", "rocchio", "rm3", "llm")], ["model", "prf", "prf", "llm"])

    def test_normalize_query(self) -> None:
        self.assertEqual(web.normalize_query("  Red   SOFA "), "red sofa")

    def test_llm_timeout_setting(self) -> None:
        self.assertEqual(web.load_settings(stub_config()).llm_timeout_s, 5.0)
        for bad in (0, -1, True, "15"):
            with self.subTest(bad=bad), self.assertRaises(ConfigError):
                web.load_settings(stub_config(llm_timeout_s=bad))

    def test_color_terms(self) -> None:
        # 逐字 analyze：Sofas → sofa（原詞，藍）、Couch → couch（擴展詞，橘）、其他不上色；原文照樣跳脫
        self.assertEqual(web.color_terms("Red Sofas & Couch*", {"sofa"}, {"couch", "red"}),
                         ":orange[Red] :blue[Sofas] & :orange[Couch\\*]")
        self.assertEqual(web.color_terms("chair", set(), set()), "chair")

    def test_query_terms_and_weights(self) -> None:
        r = web.ColumnResult("llm", "ok", model="bm25", query={"sofa": 0.6, "couch": 0.3, "red": 0.1},
                             orig={"sofa": 0.5, "red": 0.5}, expansion={"couch": 0.7, "sofa": 0.3}, source="擴展檔", lam=0.5)
        self.assertEqual(web.query_terms(r), ({"sofa", "red"}, {"couch"}))
        self.assertEqual(web.weights_markdown(r), ":blue[sofa] 0.600　:orange[couch] 0.300　:blue[red] 0.100")
        self.assertTrue(web.weights_markdown(r, limit=1).endswith("　…共 3 詞"))
        base = web.ColumnResult("bm25", "ok", model="bm25", query={"sofa": 1.0})
        self.assertEqual(web.query_terms(base), ({"sofa"}, set()))

    def test_md_escape(self) -> None:
        self.assertEqual(web.md_escape("a*b_$5 [x]"), "a\\*b\\_\\$5 \\[x\\]")
        self.assertEqual(web.md_escape("plain text"), "plain text")


class CrossRanksTest(unittest.TestCase):
    R = web.ColumnResult

    def results(self):
        return {"bm25": self.R("bm25", "ok", (("a", 3.0), ("b", 2.0))),
                "bm25f_b": self.R("bm25f_b", "ok", (("b", 5.0), ("c", 1.0), ("a", 0.5))),
                "rocchio": self.R("rocchio", "pending"),
                "llm": self.R("llm", "error", error="timeout")}

    def test_rank_index_only_ok_columns(self) -> None:
        idx = web.rank_index(self.results())
        self.assertEqual(idx, {"bm25": {"a": 1, "b": 2}, "bm25f_b": {"b": 1, "c": 2, "a": 3}})

    def test_cross_ranks(self) -> None:
        res = self.results()
        self.assertEqual(web.cross_ranks("a", res, exclude="bm25"), [("bm25f_b", "#3"), ("llm", "✕")])
        self.assertEqual(web.cross_ranks("c", res, exclude="bm25f_b"), [("bm25", "—"), ("llm", "✕")])
        self.assertEqual(web.format_cross_ranks(web.cross_ranks("c", res, exclude="bm25f_b")), "BM25 —｜LLM ✕")


class SearchServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.service = web.SearchService.from_config(stub_config())

    def test_loads_fixture_data(self) -> None:
        self.assertEqual(self.service.queries, load_queries())
        self.assertEqual(self.service.qrels, load_qrels())
        self.assertEqual(len(self.service.engine.docids()), 10)

    def test_model_columns_match_engine(self) -> None:
        engine = self.service.engine
        for text in ("red sofa", "wall clock", "zzzz"):
            results = self.service.search(text, self.service.resolve_qid(text))
            self.assertEqual(list(results), ["bm25", "bm25f_b", "rocchio", "rm3", "llm"])
            for model in ("bm25", "bm25f_b"):
                with self.subTest(text=text, model=model):
                    r = results[model]
                    self.assertEqual(r.status, "ok")
                    self.assertEqual(list(r.ranked), engine.search_text(text, model, k=self.service.depth))
            for col in ("rocchio", "llm"):  # 第 6 步起 QE 欄有結果（以 bm25 計分）
                self.assertEqual((results[col].status, results[col].model), ("ok", "bm25"))
        self.assertEqual(self.service.depth, 1000)

    def test_labels(self) -> None:
        self.assertEqual(self.service.grade_labels, {2: "Exact", 1: "Partial", 0: "Irrelevant"})
        self.assertEqual(self.service.label("0", "25"), "Exact")
        self.assertEqual(self.service.label("0", "12"), "Partial")
        self.assertEqual(self.service.label("0", "10"), "Irrelevant")
        self.assertEqual(self.service.label("0", "30"), web.UNJUDGED)
        self.assertIsNone(self.service.label(None, "25"))

    def test_ndcg10_uses_evaluate_run(self) -> None:
        from qe_ir.evaluation import evaluate

        qrels = load_qrels()
        for qid in ("0", "3", "7", "12"):
            text = self.service.query_by_qid[qid]
            results = self.service.search(text, qid)
            ndcg = self.service.ndcg10(results, qid)
            self.assertEqual(set(ndcg), {"bm25", "bm25f_b", "rocchio", "rm3", "llm"})
            for col, value in ndcg.items():
                with self.subTest(qid=qid, col=col):
                    _, per_q = evaluate.evaluate_run({qid: list(results[col].ranked)}, {qid: qrels[qid]})
                    self.assertEqual(value, per_q["ndcg@10"][qid])
                    self.assertGreaterEqual(value, 0.0)
        self.assertEqual(self.service.ndcg10(self.service.search("red sofa", None), None), {})
        mixed = {"bm25": self.service.column("bm25", "red sofa", "0"),
                 "rocchio": web.ColumnResult("rocchio", "pending"), "llm": web.ColumnResult("llm", "error")}
        self.assertEqual(set(self.service.ndcg10(mixed, "0")), {"bm25"})  # pending／error 欄沒有 nDCG

    def test_explain_sums_to_displayed_score(self) -> None:
        service = web.SearchService.from_config(stub_config(columns=[*api.MODELS, "rocchio", "llm"]))
        for q in load_queries() + [{"qid": None, "query": "red velvet sofa pillow"}]:
            results = service.search(q["query"], q["qid"])
            for col, r in results.items():
                if col in api.MODELS:
                    self.assertEqual((r.model, r.query), (col, {t: float(n) for t, n in
                                                                Counter(api.analyze(q["query"])).items()}))
                else:
                    self.assertEqual(r.query, service.qe.compose(r.orig, r.expansion, r.lam))
                for docid, score in r.ranked[:service.settings.top_k]:
                    with self.subTest(query=q["query"], col=col, docid=docid):
                        ex = service.explain(r, docid)
                        self.assertAlmostEqual(ex.total(), score, delta=1e-9)
                        self.assertEqual(sum(row["貢獻"] for row in web.explain_rows(ex)), ex.total())

    def test_stopword_only_query(self) -> None:
        r = self.service.search("the of", None)["bm25"]
        self.assertEqual((r.status, r.ranked, r.query), ("ok", (), {}))

    def test_explain_rows_columns_by_model(self) -> None:
        engine = self.service.engine
        expected = {"vsm": ["tf", "idf", "doc_norm"], "bm25": ["tf", "len", "avglen", "idf"],
                    "bm25f_a": ["tf", "len", "avglen", "w", "tf_tilde", "idf"],
                    "bm25f_b": ["tf", "len", "avglen", "w", "idf"]}
        for model, details in expected.items():
            with self.subTest(model=model):
                rows = web.explain_rows(engine.explain({"red": 0.5, "sofa": 0.5}, "3", model))
                self.assertEqual(list(rows[0]), ["詞", "欄位", "w_t", "貢獻", *details])
        self.assertEqual(web.explain_rows(engine.explain({"pillow": 1.0}, "3", "bm25")), [])

    def test_warm_up_runs_first_query(self) -> None:
        with mock.patch.object(self.service, "ndcg10", wraps=self.service.ndcg10) as ndcg:
            self.service.warm_up()
        ndcg.assert_called_once()
        self.assertEqual(ndcg.call_args.args[1], load_queries()[0]["qid"])

    def test_dot(self) -> None:
        self.assertEqual([web.dot(x) for x in ("Exact", "Partial", "Irrelevant", web.UNJUDGED)], ["🟢", "🟠", "🔴", "⚪"])
        self.assertEqual(web.dot(None), "")  # 自由輸入不顯示
        self.assertEqual(web.label_legend(), "🟢 Exact　🟠 Partial　🔴 Irrelevant　⚪ 未標註")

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


def demo_qe_mock(failures: dict):
    from qe_ir.demo import qe_adapter

    return qe_adapter.FakeB.mock_llm_client(Path(SRC).parent / "fixtures" / "llm" / "mock_responses.json",
                                         failures=failures)


def _page(src: str, overrides: dict) -> None:
    """AppTest 執行的腳本本體（必須自帶匯入）。"""
    import sys

    sys.path.insert(0, src)
    from qe_ir.demo import web

    web.app(overrides, use_local=False)


class PageTest(unittest.TestCase):
    """AppTest smoke：fixture + stub 引擎。"""

    @classmethod
    def setUpClass(cls) -> None:
        from streamlit import config, logger

        config.set_option("logger.level", "error")  # bare mode 的 ScriptRunContext 警告（之後才建立的 logger）
        logger.set_log_level("error")  # 已建立的 logger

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
        self.assertEqual([h.value for h in at.subheader], ["BM25", "Rocchio", "LLM"])
        self.assertEqual(at.selectbox(key="column_0").value, "bm25")  # 預設 BM25
        self.assertIn("qid 0", at.caption[0].value)

        at = self.search(self.page(columns=["bm25", "llm", "vsm"]), "chair")
        self.assertEqual([h.value for h in at.subheader], ["BM25", "LLM", "VSM"])
        self.assertEqual(len(at.selectbox), 1)  # 沒有可切換的欄 → 只有 WANDS 下拉選單
        self.assertIn("自由輸入", at.caption[0].value)

        at = self.search(self.page(), "red $5 *sofa*")
        self.assertIn("red \\$5 \\*sofa\\*", at.caption[0].value)

    def test_switch_first_column_without_requery(self) -> None:
        at = self.search(self.page(), "red sofa")
        service = web.SearchService.from_config(stub_config())
        results = service.search("red sofa", "0")
        with mock.patch.object(web.SearchService, "search", side_effect=AssertionError("不應重新查詢")):
            at.selectbox(key="column_0").select("bm25f_b").run()
        self.assertFalse(at.exception)
        self.assertEqual([h.value for h in at.subheader], ["BM25F-b", "Rocchio", "LLM"])
        bm25f = results["bm25f_b"].ranked
        self.assertTrue(at.columns[0].expander[0].label.split("#1")[1].strip().endswith(f"{bm25f[0][1]:.4f}"))
        ndcg = service.ndcg10(results, "0")
        self.assertIn(f"**nDCG@10** {ndcg['bm25f_b']:.4f}", [m.value for m in at.columns[0].markdown])
        # Rocchio、LLM 仍以 BM25 計分，結果不變；跨欄名次改看目前顯示的 BM25F-b
        self.assertEqual(at.columns[1].caption[1].value, web.weights_markdown(results["rocchio"]))
        card = at.columns[1].expander[0]
        rocchio_top = results["rocchio"].ranked[0][0]
        rank = [d for d, _ in bm25f].index(rocchio_top) + 1
        others = [c.value for c in card.caption if "其他欄" in c.value][0]
        self.assertIn(f"其他欄：BM25F-b #{rank}｜LLM #", others)
        self.assertNotIn("BM25 #", others)

    def test_switch_prf_column_to_rm3_without_requery(self) -> None:
        """第二欄 Rocchio → RM3：只換顯示，不重新查詢；來源、λ、權重、nDCG@10、跨欄名次與分數拆解都換成 RM3。"""
        at = self.search(self.page(), "red sofa")
        self.assertEqual(at.selectbox(key="column_1").value, "rocchio")  # 預設 Rocchio
        self.assertEqual(at.selectbox(key="column_1").label, "偽相關回饋（PRF）")
        service = web.SearchService.from_config(stub_config())
        results = service.search("red sofa", "0")
        with mock.patch.object(web.SearchService, "search", side_effect=AssertionError("不應重新查詢")):
            at.selectbox(key="column_1").select("rm3").run()
        self.assertFalse(at.exception)
        self.assertEqual([h.value for h in at.subheader], ["BM25", "RM3", "LLM"])
        rm3 = results["rm3"]
        col = at.columns[1]
        self.assertEqual(col.caption[0].value, "來源：擴展檔　λ = 0.5")  # config.toml lambda_rm3
        self.assertEqual(col.caption[1].value, web.weights_markdown(rm3))
        self.assertIn(":orange[", col.caption[1].value)  # 擴展詞高亮
        ndcg = service.ndcg10(results, "0")
        self.assertIn(f"**nDCG@10** {ndcg['rm3']:.4f}", [m.value for m in col.markdown])
        top, score = rm3.ranked[0]
        self.assertTrue(col.expander[0].label.endswith(f"{score:.4f}"))
        self.assertTrue(any("分數拆解" in m.value and "BM25" in m.value for m in col.expander[0].markdown))
        # 跨欄名次只看目前顯示的三欄：BM25 欄卡片列出 RM3，不列 Rocchio
        others = [c.value for c in at.columns[0].expander[0].caption if "其他欄" in c.value][0]
        self.assertIn("RM3 #", others)
        self.assertNotIn("Rocchio", others)
        bm25_top = results["bm25"].ranked[0][0]
        rank = [d for d, _ in rm3.ranked].index(bm25_top) + 1 if bm25_top in dict(rm3.ranked) else None
        self.assertIn(f"RM3 #{rank}" if rank else "RM3 —", others)

    def test_service_marks_failed_llm_column(self) -> None:
        service = web.SearchService.from_config(stub_config())
        service.qe._llm_client = demo_qe_mock({"red velvet": [TimeoutError("slow")]})
        results = service.search("red velvet", None)
        self.assertEqual({c: r.status for c, r in results.items()},
                         {"bm25": "ok", "bm25f_b": "ok", "rocchio": "ok", "rm3": "ok", "llm": "timeout"})
        self.assertIn("TimeoutError", results["llm"].error)
        docid = results["bm25"].ranked[0][0]
        self.assertEqual(web.cross_ranks(docid, results, "bm25")[-1], ("llm", "✕"))

    def test_cards_and_cross_ranks(self) -> None:
        at = self.search(self.page(top_k=3), "red sofa")
        self.assertFalse(at.exception)
        service = web.SearchService.from_config(stub_config())
        results = service.search("red sofa", "0")
        bm25 = results["bm25"].ranked[:3]
        cards = at.columns[0].expander
        self.assertEqual(len(cards), 3)
        for rank, (card, (docid, score)) in enumerate(zip(cards, bm25), 1):
            with self.subTest(docid=docid):
                self.assertIn(f"#{rank}　", card.label)
                self.assertTrue(card.label.endswith(f"{score:.4f}"))
                expected = web.format_cross_ranks(web.cross_ranks(
                    docid, {n: results[n] for n in ("bm25", "rocchio", "llm")}, exclude="bm25"))
                self.assertIn(f"docid {docid}　｜　其他欄：{expected}", [c.value for c in card.caption])
                self.assertNotIn("BM25F-b", expected)  # 未顯示的方法不列入跨欄名次
        # 跨欄名次只在卡片展開的內容裡，不在卡片下方
        outside = [c.value for c in at.columns[0].caption if "其他欄" in c.value]
        self.assertEqual(len(outside), len(cards))  # 欄的 caption 只有卡片內那幾行
        self.assertEqual(len(at.columns[2].expander), 3)

    def test_empty_description(self) -> None:
        at = self.search(self.page(top_k=1), "red sofa")  # BM25 #1 是 docid 25，description 為空
        card = at.columns[0].expander[0]
        self.assertIn("（無描述）", [m.value for m in card.markdown])

    def test_select_wands_query_searches_with_labels_and_ndcg(self) -> None:
        at = self.page()
        at.selectbox(key="wands_qid").select("0").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.text_input(key="query_text").value, "red sofa")
        self.assertIn("qid 0", at.caption[0].value)
        service = web.SearchService.from_config(stub_config())
        results = service.search("red sofa", "0")
        ndcg = service.ndcg10(results, "0")
        self.assertIn("🟢 Exact　🟠 Partial　🔴 Irrelevant　⚪ 未標註", at.caption[0].value)
        for i, col in enumerate(["bm25", "rocchio", "llm"]):
            self.assertEqual([m.value for m in at.columns[i].markdown if "nDCG@10" in m.value],
                             [f"**nDCG@10** {ndcg[col]:.4f}"])
            dots = [card.label.split(" ")[0] for card in at.columns[i].expander]
            self.assertEqual(dots, [web.dot(service.label("0", d)) for d, _ in results[col].ranked[:10]])
        self.assertEqual(at.columns[1].caption[0].value, "來源：擴展檔　λ = 0.6")  # config.toml lambda_rocchio
        self.assertFalse([c for c in at.caption if "badge[" in c.value])  # 不再有獨立徽章

    def test_missing_expansions_page(self) -> None:
        """擴展檔都不存在（新 clone）：頁面照常啟動；Rocchio 欄來源為即時，LLM 欄顯示缺檔錯誤，其他欄照常。"""
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            missing = {"qe_impl": "b", "rocchio_expansion": str(Path(tmp) / "r.jsonl"),
                       "llm_expansion": str(Path(tmp) / "l.jsonl")}
            at = self.page(**missing)
            self.assertFalse(at.exception)
            at.selectbox(key="wands_qid").select("0").run()
            self.assertFalse(at.exception)
            self.assertEqual(at.columns[1].caption[0].value, "來源：即時　λ = 0.6")
            self.assertEqual(len(at.error), 1)
            self.assertEqual(len(at.columns[2].error), 1)
            self.assertIn("缺少 LLM 擴展檔", at.columns[2].error[0].value)
            self.assertIn("qe llm-generate --postprocess-only", at.columns[2].error[0].value)
            captions = [c.value for c in at.columns[2].caption]
            self.assertTrue(any("重新啟動 demo" in c for c in captions), captions)
            self.assertFalse(any("重試" in c for c in captions), captions)  # 缺擴展檔：重試無效，不顯示重試說明
            service = web.SearchService.from_config(stub_config(**missing))
            results = service.search("red sofa", "0")
            for i, col in enumerate(("bm25", "rocchio")):  # 其他欄照常顯示卡片
                self.assertEqual(len(at.columns[i].expander), min(10, len(results[col].ranked)))
                self.assertGreater(len(at.columns[i].expander), 0)

    def test_select_after_free_text_submit_searches_again(self) -> None:
        # bug：選過 WANDS query 後改成自由輸入並送出，再選同一個 query 不會觸發查詢（下拉選單的值沒變）
        at = self.page()
        at.selectbox(key="wands_qid").select("0").run()
        self.assertIn("qid 0", at.caption[0].value)
        at = self.search(at, "big red sofa")
        self.assertIn("自由輸入", at.caption[0].value)
        self.assertIsNone(at.selectbox(key="wands_qid").value)  # 手動送出後下拉選單重設為未選取
        at.selectbox(key="wands_qid").select("0").run()
        self.assertFalse(at.exception)
        self.assertIn("qid 0", at.caption[0].value)
        self.assertEqual(at.text_input(key="query_text").value, "red sofa")
        at = self.search(at, "big red sofa")
        at.selectbox(key="wands_qid").select("3").run()
        self.assertIn("qid 3", at.caption[0].value)

    def test_free_text_has_no_labels_or_ndcg(self) -> None:
        at = self.search(self.page(), "red velvet")
        self.assertFalse([m for m in at.markdown if "nDCG" in m.value])
        self.assertTrue(all(card.label.startswith("#") for card in at.expander))  # 沒有標註圓點
        self.assertNotIn("🟢", at.caption[0].value)

    def test_card_shows_explain_table(self) -> None:
        at = self.search(self.page(top_k=2), "red sofa")
        service = web.SearchService.from_config(stub_config())
        results = service.search("red sofa", "0")
        for i, col in enumerate(["bm25", "rocchio"]):
            cards = at.columns[i].expander
            for card, (docid, score) in zip(cards, results[col].ranked[:2]):
                with self.subTest(col=col, docid=docid):
                    ex = service.explain(results[col], docid)
                    self.assertEqual(len(card.dataframe), 1)
                    self.assertEqual(len(card.dataframe[0].value), len(ex.items))
                    self.assertIn(f"各項加總 {ex.total():.6f}；顯示分數 {score:.6f}", [c.value for c in card.caption])
                    self.assertFalse(card.warning)

    def test_zero_results(self) -> None:
        at = self.search(self.page(), "zzzz")
        self.assertEqual([i.value for i in at.columns[0].info], ["無結果"])

    def test_results_survive_rerun_without_submit(self) -> None:
        at = self.search(self.page(), "red sofa")
        at.text_input(key="query_text").input("wall clock").run()  # 改了輸入但沒送出
        self.assertIn("red sofa", at.caption[0].value)
        self.assertEqual(len(at.columns[0].expander), len(self.page_cards("red sofa")))

    def page_cards(self, text: str):
        return web.SearchService.from_config(stub_config()).engine.search_text(text, "bm25", k=10)

    def test_llm_failure_only_affects_llm_column(self) -> None:
        # qe_impl = fake 沒有即時 LLM：llm = live 時自由輸入的 LLM 欄必定失敗（UI 端的真實失敗路徑）
        at = self.search(self.page(llm="live"), "red velvet sofa")
        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 1)
        self.assertEqual(len(at.columns[2].error), 1)
        self.assertIn("沒有即時 LLM", at.columns[2].error[0].value)
        self.assertIn("其他欄不受影響；再按一次「搜尋」重試。失敗的結果不寫入任何快取。",
                      [c.value for c in at.columns[2].caption])  # 即時失敗：維持重試說明
        for i in range(2):
            self.assertGreater(len(at.columns[i].expander), 0)
        others = [c.value for c in at.columns[0].caption if "其他欄" in c.value]
        self.assertTrue(others and all(c.endswith("LLM ✕") for c in others), others)

    def test_missing_api_key_is_a_setup_notice(self) -> None:
        """預設 live + B 的實作、沒有 API key：自由輸入的 LLM 欄顯示設定說明（不提示重試），其他欄照常。"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LLM_API_KEY": ""}):
            at = self.search(self.page(qe_impl="b", llm="live", llm_reuse_cache=True,
                                       llm_demo_cache_dir=str(Path(tmp) / "llm_demo")), "red velvet sofa")
        self.assertFalse(at.exception)
        self.assertEqual(len(at.error), 0)
        llm = at.columns[2]
        self.assertEqual(len(llm.warning), 1)
        self.assertIn("未設定 API key", llm.warning[0].value)
        self.assertIn("WANDS query", llm.warning[0].value)
        captions = [c.value for c in llm.caption]
        self.assertIn("其他欄不受影響。這是設定問題，重試無效；設定完成後重新啟動 demo。", captions)
        self.assertFalse(any("重試。" in c and "再按一次" in c for c in captions))
        for i in range(2):
            self.assertGreater(len(at.columns[i].expander), 0)

    def test_highlight_and_weights_on_page(self) -> None:
        at = self.search(self.page(), "big red sofa")  # 自由輸入（非 fixture query）→ Mock LLM 擴展（couch…）
        llm = at.columns[2]
        self.assertTrue(llm.caption[0].value.startswith("來源：即時（Mock LLM）"))
        weights = [c.value for c in llm.caption if ":blue[" in c.value][0]
        self.assertIn(":blue[sofa]", weights)
        self.assertIn(":orange[couch]", weights)
        self.assertIn(":blue[", llm.expander[0].label)
        self.assertNotIn(":orange[", at.columns[0].expander[0].label)  # 排序模型欄沒有擴展詞

    def test_empty_query_warns(self) -> None:
        at = self.search(self.page(), "   ")
        self.assertEqual(len(at.warning), 1)
        self.assertEqual(len(at.subheader), 0)


if __name__ == "__main__":
    unittest.main()
