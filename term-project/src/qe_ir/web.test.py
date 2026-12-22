"""`qe_ir/web.py` 測試（T03）：設定檢查、查詢服務、`demo` 子命令、Streamlit 頁面（AppTest，fixture + stub 引擎）。"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
from collections import Counter
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC))

from qe_ir import api, web
from qe_ir.config import ConfigError
from qe_ir.testing import fixture_path, load_expansions, load_qrels, load_queries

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


class FakeBTest(unittest.TestCase):
    """暫代品與 B 分支 38526d2 的 compose／load_expansions_jsonl 行為一致（邊界條件）。"""

    def test_compose(self) -> None:
        c = web.FakeB.compose
        self.assertEqual(c({"a": 0.5, "b": 0.5}, {"b": 0.5, "c": 0.5}, 0.6), {"a": 0.3, "b": 0.5, "c": 0.2})
        self.assertEqual(c({"a": 1.0}, {}, 0.3), {"a": 1.0})
        self.assertEqual(c({}, {"c": 1.0}, 0.3), {"c": 1.0})
        self.assertEqual(c({}, {}, 0.3), {})
        for bad in (-0.1, 1.5, True):
            with self.subTest(lam=bad), self.assertRaises(ValueError):
                c({"a": 1.0}, {"b": 1.0}, bad)

    def test_load_expansions_guards(self) -> None:
        import tempfile

        good = {"qid": "1", "query": "q", "method": "rocchio", "orig": {}, "expansion": {},
                "meta": {"analyzer_ver": "v1"}}
        with tempfile.TemporaryDirectory() as tmp:
            demo = Path(tmp) / "llm_demo" / "x.jsonl"
            demo.parent.mkdir()
            demo.write_text(json.dumps(good) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                web.FakeB.load_expansions_jsonl(demo)
            path = Path(tmp) / "x.jsonl"
            path.write_text(json.dumps(good) + "\n\n", encoding="utf-8")
            self.assertEqual(len(web.FakeB.load_expansions_jsonl(path, expected_analyzer_ver="v1")), 1)
            with self.assertRaises(ValueError):
                web.FakeB.load_expansions_jsonl(path, expected_analyzer_ver="v2")
            path.write_text(json.dumps({**good, "qid": None}) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                web.FakeB.load_expansions_jsonl(path)

    def test_mock_client_and_live_record(self) -> None:
        client = web.FakeB.mock_llm_client(fixture_path("llm", "mock_responses.json"))
        rec = web.FakeB.expand_query_live_for_demo("red sofa", client, model="mock", prompt_template="{query}")
        expected = {e["query"]: e for e in load_expansions("llm")}["red sofa"]
        self.assertEqual((rec["qid"], rec["raw"]), (None, expected["raw"]))
        for key in ("orig", "expansion"):
            self.assertEqual(rec[key].keys(), expected[key].keys())
            self.assertAlmostEqual(sum(rec[key].values()), 1.0)
        rec = web.FakeB.expand_query_live_for_demo("ottoman", client, model="mock", prompt_template="{query}")
        self.assertEqual(rec["expansion"], {})  # 沒有固定回應 → 空擴展（compose 退回 orig）


class QEAdapterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.service = web.SearchService.from_config(stub_config())
        cls.qe = cls.service.qe

    def test_wands_query_reads_expansion_file(self) -> None:
        for method in ("rocchio", "llm"):
            for rec in load_expansions(method):
                with self.subTest(method=method, qid=rec["qid"]):
                    exp = getattr(self.qe, method)(rec["query"], rec["qid"])
                    self.assertEqual((exp.orig, exp.expansion, exp.source), (rec["orig"], rec["expansion"], "擴展檔"))

    def test_same_qid_different_text_is_not_matched(self) -> None:
        # fixture 擴展檔 qid 0 = "red sofa"；同 qid 但文字不同（如 WANDS qid 0 "salon chair"）不可誤配
        exp = self.qe.rocchio("salon chair", "0")
        self.assertNotEqual(exp.source, "擴展檔")

    def test_free_text_goes_live(self) -> None:
        exp = self.qe.rocchio("red velvet sofa", None)
        self.assertTrue(exp.source.startswith("即時"))
        self.assertEqual(exp.expansion, exp.orig)  # stub：expansion = orig
        self.assertAlmostEqual(sum(exp.orig.values()), 1.0)
        exp = self.qe.llm("red sofa", None)
        self.assertEqual(exp.source, "即時（Mock LLM）")
        self.assertIn("couch", exp.expansion)

    def test_lambda_from_config(self) -> None:
        self.assertEqual(self.qe.lam("rocchio"), (0.5, False))  # main 的 config 尚無 [qe] lambda_*
        cfg = stub_config()
        cfg.data["qe"]["lambda_rocchio"] = 0.6
        qe = web.QEAdapter(self.service.engine, cfg, web.load_settings(cfg))
        self.assertEqual(qe.lam("rocchio"), (0.6, True))

    def test_qe_column_scores_composed_query_with_bm25(self) -> None:
        r = self.service.column("rocchio", "red sofa", "0")
        rec = {e["qid"]: e for e in load_expansions("rocchio")}["0"]
        final = web.FakeB.compose(rec["orig"], rec["expansion"], 0.5)
        self.assertEqual((r.model, r.query, r.lam_from_config), ("bm25", final, False))
        self.assertEqual(list(r.ranked), self.service.engine.search(final, "bm25", k=1000))

    def test_service_requires_adapter_for_qe_columns(self) -> None:
        s = self.service
        with self.assertRaises(ValueError):
            web.SearchService(s.engine, s.queries, s.qrels, s.settings, s.depth, s.grade_labels)

    def test_invalid_impl_settings(self) -> None:
        for override in ({"qe_impl": "c"}, {"llm": "gpt"}):
            with self.subTest(override=override), self.assertRaises(ConfigError):
                web.load_settings(stub_config(**override))


@unittest.skipUnless(importlib.util.find_spec("qe_ir.prf") and importlib.util.find_spec("qe_ir.llm"),
                     "B 的 prf／qe／llm 尚未 merge 進 main（J2 時自動執行）")
class RealBTest(unittest.TestCase):
    """J2：`qe_impl = "b"` 以 B 的實作跑與 FakeB 相同的流程（fixture + stub 引擎 + Mock LLM）。"""

    def test_real_b_end_to_end(self) -> None:
        service = web.SearchService.from_config(stub_config(qe_impl="b"))
        self.assertIs(service.qe.b, web.RealB)
        for q in load_queries():
            results = service.search(q["query"], q["qid"])
            for col in ("rocchio", "llm"):
                with self.subTest(qid=q["qid"], col=col):
                    r = results[col]
                    self.assertEqual((r.status, r.source), ("ok", "擴展檔"))
                    self.assertEqual(r.query, web.RealB.compose(r.orig, r.expansion, r.lam))
        r = service.column("rocchio", "red velvet sofa", None)
        self.assertEqual(r.status, "ok")
        self.assertAlmostEqual(sum(r.expansion.values()), 1.0, places=5)
        r = service.column("llm", "red sofa", None)
        self.assertIn("couch", r.expansion)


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
            self.assertEqual(list(results), ["bm25", "bm25f_b", "rocchio", "llm"])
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
        from qe_ir import evaluate

        qrels = load_qrels()
        for qid in ("0", "3", "7", "12"):
            text = self.service.query_by_qid[qid]
            results = self.service.search(text, qid)
            ndcg = self.service.ndcg10(results, qid)
            self.assertEqual(set(ndcg), {"bm25", "bm25f_b", "rocchio", "llm"})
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

    def test_badge(self) -> None:
        self.assertEqual(web.badge("Exact"), ":green-badge[Exact]")
        self.assertEqual(web.badge("Partial"), ":orange-badge[Partial]")
        self.assertEqual(web.badge("Irrelevant"), ":red-badge[Irrelevant]")
        self.assertEqual(web.badge(web.UNJUDGED), ":gray-badge[未標註]")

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
        self.assertEqual([h.value for h in at.subheader], ["BM25", "BM25F-b", "Rocchio", "LLM"])
        self.assertIn("qid 0", at.caption[0].value)

        at = self.search(self.page(columns=["bm25", "llm", "vsm"]), "chair")
        self.assertEqual([h.value for h in at.subheader], ["BM25", "LLM", "VSM"])
        self.assertIn("自由輸入", at.caption[0].value)

        at = self.search(self.page(), "red $5 *sofa*")
        self.assertIn("red \\$5 \\*sofa\\*", at.caption[0].value)

    def test_cards_and_cross_ranks(self) -> None:
        at = self.search(self.page(top_k=3), "red sofa")
        self.assertFalse(at.exception)
        service = web.SearchService.from_config(stub_config())
        bm25 = service.engine.search_text("red sofa", "bm25", k=3)
        bm25f = [d for d, _ in service.engine.search_text("red sofa", "bm25f_b", k=1000)]
        cards = at.columns[0].expander
        self.assertEqual(len(cards), 3)
        for rank, (card, (docid, score)) in enumerate(zip(cards, bm25), 1):
            self.assertTrue(card.label.startswith(f"#{rank}"))
            self.assertIn(f"{score:.4f}", card.label)
        captions = [c.value for c in at.columns[0].caption]  # 第 4 步起卡片下方為「徽章　跨欄名次」
        self.assertTrue(any(f"BM25F-b #{bm25f.index(bm25[0][0]) + 1}｜" in c for c in captions), captions)
        rocchio = [d for d, _ in service.search("red sofa", "0")["rocchio"].ranked]
        expected = f"Rocchio #{rocchio.index(bm25[0][0]) + 1}" if bm25[0][0] in rocchio else "Rocchio —"
        self.assertTrue(any(expected in c for c in captions), captions)
        self.assertEqual(len(at.columns[2].expander), 3)

    def test_select_wands_query_searches_with_labels_and_ndcg(self) -> None:
        at = self.page()
        at.selectbox(key="wands_qid").select("0").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.text_input(key="query_text").value, "red sofa")
        self.assertIn("qid 0", at.caption[0].value)
        service = web.SearchService.from_config(stub_config())
        results = service.search("red sofa", "0")
        ndcg = service.ndcg10(results, "0")
        for i, col in enumerate(["bm25", "bm25f_b", "rocchio", "llm"]):
            self.assertEqual([m.value for m in at.columns[i].markdown if "nDCG@10" in m.value],
                             [f"**nDCG@10** {ndcg[col]:.4f}"])
            footers = [c.value for c in at.columns[i].caption if "badge[" in c.value]
            expected = [web.badge(service.label("0", d)) for d, _ in results[col].ranked[:10]]
            self.assertEqual([f.split("　")[0] for f in footers], expected)
        self.assertEqual(at.columns[2].caption[0].value, "來源：擴展檔　λ 未定（暫用 0.5）")

    def test_free_text_has_no_labels_or_ndcg(self) -> None:
        at = self.search(self.page(), "red velvet")
        self.assertFalse([m for m in at.markdown if "nDCG" in m.value])
        self.assertFalse([c for c in at.caption if "badge[" in c.value])

    def test_card_shows_explain_table(self) -> None:
        at = self.search(self.page(top_k=2), "red sofa")
        service = web.SearchService.from_config(stub_config())
        results = service.search("red sofa", "0")
        for i, col in enumerate(["bm25", "bm25f_b"]):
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

    def test_empty_query_warns(self) -> None:
        at = self.search(self.page(), "   ")
        self.assertEqual(len(at.warning), 1)
        self.assertEqual(len(at.subheader), 0)


if __name__ == "__main__":
    unittest.main()
