"""`qe_ir/qe_adapter.py` 測試（T03-01）：轉接層的暫代品（FakeB）、`QEAdapter`、B 的實作（RealB，B merge 後執行）。"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.demo import qe_adapter, web
from qe_ir.core.config import ConfigError
from qe_ir.core.testing import fixture_path, load_expansions, load_queries


_TMP = tempfile.TemporaryDirectory()
DEMO_CACHE = Path(_TMP.name) / "cache" / "llm_demo"  # 測試的 demo 快取（不碰 output/cache/）


def stub_config(**overrides):
    """config.toml（不讀本機覆寫）+ stub 引擎 + 暫存的 demo 快取 + fixture 擴展檔與暫代品 + 指定的 `[demo]` 覆寫。

    config.toml 的預設是 `llm = "live"`；測試一律明確指定 `llm = "mock"`（要測 live 時另外注入 Mock client）。
    """
    return web.demo_config({"engine": "stub", "llm_demo_cache_dir": str(DEMO_CACHE), "qe_impl": "fake", "rocchio_expansion": "fixtures/expansions/rocchio__fixture.jsonl", "rm3_expansion": "fixtures/expansions/rm3__fixture.jsonl", "llm_expansion": "fixtures/expansions/llm__fixture.jsonl",
                            "llm": "mock", **overrides}, use_local=False)


class _NoRealLLMClient:
    """測試防護：測試一律使用 Mock，任何路徑建立 B 的真實 client（OpenAICompatClient）都直接失敗，絕不呼叫 API。"""

    def __init__(self, *args, **kwargs) -> None:
        raise AssertionError("測試不得建立真實的 LLM client")


_GUARD = mock.patch("qe_ir.expansion.llm.OpenAICompatClient", _NoRealLLMClient)


def setUpModule() -> None:
    _GUARD.start()


def tearDownModule() -> None:
    _GUARD.stop()


class FakeBTest(unittest.TestCase):
    """暫代品與 B 分支 38526d2 的 compose／load_expansions_jsonl 行為一致（邊界條件）。"""

    def test_compose(self) -> None:
        c = qe_adapter.FakeB.compose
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
                qe_adapter.FakeB.load_expansions_jsonl(demo)
            path = Path(tmp) / "x.jsonl"
            path.write_text(json.dumps(good) + "\n\n", encoding="utf-8")
            self.assertEqual(len(qe_adapter.FakeB.load_expansions_jsonl(path, expected_analyzer_ver="v1")), 1)
            with self.assertRaises(ValueError):
                qe_adapter.FakeB.load_expansions_jsonl(path, expected_analyzer_ver="v2")
            path.write_text(json.dumps({**good, "qid": None}) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                qe_adapter.FakeB.load_expansions_jsonl(path)

    def test_mock_client_and_live_record(self) -> None:
        client = qe_adapter.FakeB.mock_llm_client(fixture_path("llm", "mock_responses.json"))
        rec = qe_adapter.FakeB.expand_query_live_for_demo("red sofa", client, model="mock", prompt_template="{query}",
                                                    demo_cache_dir=DEMO_CACHE)
        expected = {e["query"]: e for e in load_expansions("llm")}["red sofa"]
        self.assertEqual((rec["qid"], rec["raw"]), (None, expected["raw"]))
        for key in ("orig", "expansion"):
            self.assertEqual(rec[key].keys(), expected[key].keys())
            self.assertAlmostEqual(sum(rec[key].values()), 1.0)
        rec = qe_adapter.FakeB.expand_query_live_for_demo("ottoman", client, model="mock", prompt_template="{query}",
                                                    demo_cache_dir=DEMO_CACHE)
        self.assertEqual(rec["expansion"], {})  # 沒有固定回應 → 空擴展（compose 退回 orig）


class APITimeoutError(Exception):
    """模擬 openai.APITimeoutError（名稱含 Timeout）。"""


class LiveFailureTest(unittest.TestCase):
    def test_describe_failure(self) -> None:
        self.assertEqual(qe_adapter.describe_failure(TimeoutError("slow")).kind, "timeout")
        self.assertEqual(qe_adapter.describe_failure(APITimeoutError("x")).kind, "timeout")
        err = qe_adapter.describe_failure(RuntimeError("bad key sk-SECRET in header"), ("sk-SECRET",))
        self.assertEqual((err.kind, err.message), ("error", "RuntimeError: bad key *** in header"))
        self.assertTrue(qe_adapter.describe_failure(ValueError("x" * 500)).message.endswith("…"))
        self.assertEqual(qe_adapter.describe_failure(KeyError()).message, "KeyError")


class DemoCacheIsolationTest(unittest.TestCase):
    """只寫 llm_demo（成功時），失敗不寫；正式快取與其他目錄不被寫入（CONTRACTS §9-7）。"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.demo = self.root / "cache" / "llm_demo"
        self.formal = self.root / "cache" / "llm"
        self.formal.mkdir(parents=True)
        (self.formal / "existing.json").write_text("{}", encoding="utf-8")

    def files(self) -> list[Path]:
        return sorted(p.relative_to(self.root) for p in self.root.rglob("*") if p.is_file())

    def adapter(self, client=None, **overrides):
        cfg = stub_config(**{"llm_demo_cache_dir": str(self.demo), **overrides})
        service = web.SearchService.from_config(cfg)
        return qe_adapter.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)

    def mock(self, **failures):
        return qe_adapter.FakeB.mock_llm_client(fixture_path("llm", "mock_responses.json"), failures=failures)

    def test_success_writes_one_demo_file_only(self) -> None:
        exp = self.adapter().llm("red sofa", None)
        self.assertIn("couch", exp.expansion)
        written = [f for f in self.files() if f.name != "existing.json"]
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0].parent, Path("cache/llm_demo"))
        rec = json.loads((self.root / written[0]).read_text(encoding="utf-8"))
        self.assertEqual((rec["prompt"], rec["text"]), ("red sofa", load_expansions("llm")[0]["raw"]))
        self.assertEqual(self.files().count(Path("cache/llm/existing.json")), 1)

    def test_failure_and_timeout_write_nothing(self) -> None:
        for exc, kind in ((TimeoutError("slow"), "timeout"), (ConnectionError("down"), "error")):
            with self.subTest(kind=kind):
                with self.assertRaises(qe_adapter.LiveLLMError) as ctx:
                    self.adapter(self.mock(**{"red sofa": [exc]})).llm("red sofa", None)
                self.assertEqual(ctx.exception.kind, kind)
                self.assertEqual(self.files(), [Path("cache/llm/existing.json")])

    def test_retry_after_failure_succeeds(self) -> None:
        adapter = self.adapter(self.mock(**{"red sofa": [TimeoutError("slow")]}))
        with self.assertRaises(qe_adapter.LiveLLMError):
            adapter.llm("red sofa", None)
        self.assertIn("couch", adapter.llm("red sofa", None).expansion)  # 再試一次（Mock 只失敗一次）

    def test_wands_query_never_calls_llm(self) -> None:
        client = self.mock(**{"red sofa": [TimeoutError("slow")]})
        exp = self.adapter(client).llm("red sofa", "0")
        self.assertEqual((exp.source, client.calls), ("擴展檔", []))
        self.assertEqual(self.files(), [Path("cache/llm/existing.json")])

    def test_live_without_b_is_an_llm_error(self) -> None:
        with self.assertRaises(qe_adapter.LiveLLMError) as ctx:
            self.adapter(llm="live").llm("red sofa", None)
        self.assertIn("沒有即時 LLM", ctx.exception.message)
        self.assertEqual(self.files(), [Path("cache/llm/existing.json")])

    def test_demo_dir_must_be_llm_demo(self) -> None:
        with self.assertRaises(ValueError):
            self.adapter(llm_demo_cache_dir=str(self.formal))
        with self.assertRaises(ValueError):
            qe_adapter.FakeB.expand_query_live_for_demo("red sofa", self.mock(), model="m", prompt_template="{query}",
                                                    demo_cache_dir=self.formal)
        self.assertEqual(self.files(), [Path("cache/llm/existing.json")])


class QEAdapterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()  # 獨立的 demo 快取：其他測試寫入的 "red sofa" 不會讓這裡命中
        cls.addClassCleanup(tmp.cleanup)
        cls.service = web.SearchService.from_config(stub_config(llm_demo_cache_dir=str(Path(tmp.name) / "llm_demo")))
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
        self.assertEqual(self.qe.lam("rocchio"), (0.6, True))  # config.toml [qe] lambda_rocchio（D-20）
        cfg = stub_config()
        del cfg.data["qe"]["lambda_rocchio"]  # 缺值時 fallback 到 DEFAULT_LAMBDA
        qe = qe_adapter.QEAdapter(self.service.engine, cfg, web.load_settings(cfg))
        self.assertEqual(qe.lam("rocchio"), (qe_adapter.DEFAULT_LAMBDA, False))

    def test_qe_column_scores_composed_query_with_bm25(self) -> None:
        r = self.service.column("rocchio", "red sofa", "0")
        rec = {e["qid"]: e for e in load_expansions("rocchio")}["0"]
        final = qe_adapter.FakeB.compose(rec["orig"], rec["expansion"], 0.6)  # config.toml lambda_rocchio
        self.assertEqual((r.model, r.query, r.lam_from_config), ("bm25", final, True))
        self.assertEqual(list(r.ranked), self.service.engine.search(final, "bm25", k=1000))

    def test_service_requires_adapter_for_qe_columns(self) -> None:
        s = self.service
        with self.assertRaises(ValueError):
            web.SearchService(s.engine, s.queries, s.qrels, s.settings, s.depth, s.grade_labels)

    def test_invalid_impl_settings(self) -> None:
        for override in ({"qe_impl": "c"}, {"llm": "gpt"}):
            with self.subTest(override=override), self.assertRaises(ConfigError):
                web.load_settings(stub_config(**override))


@unittest.skipUnless(importlib.util.find_spec("qe_ir.expansion.prf"), "B 的 prf 尚未 merge 進 main")
class RM3ColumnTest(unittest.TestCase):
    """RM3 欄比照 Rocchio：WANDS query 讀擴展檔、自由輸入用 B 的 RM3Expander 即時計算；λ = [qe] lambda_rm3，以 bm25 計分。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = stub_config(qe_impl="b")
        cls.service = web.SearchService.from_config(cls.cfg)

    def test_wands_query_reads_rm3_file(self) -> None:
        for rec in load_expansions("rm3"):
            with self.subTest(qid=rec["qid"]):
                r = self.service.column("rm3", rec["query"], rec["qid"])
                self.assertEqual((r.status, r.source, r.model, r.lam, r.lam_from_config), ("ok", "擴展檔", "bm25", 0.5, True))
                self.assertEqual((r.orig, r.expansion), (rec["orig"], rec["expansion"]))
                final = qe_adapter.RealB.compose(rec["orig"], rec["expansion"], 0.5)
                self.assertEqual(r.query, final)
                self.assertEqual(list(r.ranked), self.service.engine.search(final, "bm25", k=1000))

    def test_free_text_matches_b_rm3_expander(self) -> None:
        from qe_ir.expansion.prf import RM3Expander

        expander = RM3Expander.from_config(self.service.engine, self.cfg)
        for text in ("red velvet sofa", "wall clock", "zzzz"):
            with self.subTest(text=text):
                r = self.service.column("rm3", text, None)
                orig, expansion = expander.expand(text)
                self.assertEqual((r.status, r.source), ("ok", "即時"))
                self.assertEqual((r.orig, r.expansion), (orig, expansion))
                self.assertEqual(r.query, qe_adapter.RealB.compose(orig, expansion, 0.5))

    def test_fake_rm3_is_stub(self) -> None:
        r = web.SearchService.from_config(stub_config()).column("rm3", "red velvet sofa", None)
        self.assertEqual((r.source, r.expansion), ("即時（stub：expansion = orig）", r.orig))


class MissingExpansionTest(unittest.TestCase):
    """新 clone 的 repo 沒有 output/expansions/：demo 照常啟動（Rocchio 即時計算；LLM 欄對 WANDS query 顯示錯誤）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.demo = self.tmp / "llm_demo"
        self.wands = load_queries()[0]  # fixture 的 WANDS query（qid 0，red sofa）

    def build(self, **overrides):
        """以 B 的實作建立查詢服務（同 J2 的 config），回傳 (service, stderr 內容)。"""
        cfg = stub_config(qe_impl="b", llm_demo_cache_dir=str(self.demo), **overrides)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            service = web.SearchService.from_config(cfg)
        return service, cfg, err.getvalue()

    def test_missing_rocchio_falls_back_to_live_expand(self) -> None:
        service, cfg, err = self.build(rocchio_expansion=str(self.tmp / "rocchio__none.jsonl"))
        lines = [line for line in err.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("找不到 Rocchio 擴展檔", lines[0])
        self.assertIn("qe rocchio", lines[0])
        results = service.search(self.wands["query"], self.wands["qid"])
        self.assertEqual({c: r.status for c, r in results.items()}, dict.fromkeys(results, "ok"))
        r = results["rocchio"]
        self.assertEqual(r.source, "即時")
        orig, expansion = qe_adapter.RealB.rocchio_expander(service.engine, cfg).expand(self.wands["query"])
        self.assertEqual((r.orig, r.expansion), (orig, expansion))  # 與 B 的 expand() 相同
        self.assertEqual(r.query, qe_adapter.RealB.compose(orig, expansion, r.lam))
        self.assertEqual(results["llm"].source, "擴展檔")  # LLM 擴展檔仍在：不受影響

    def test_missing_rm3_falls_back_to_live_expand(self) -> None:
        service, cfg, err = self.build(rm3_expansion=str(self.tmp / "rm3__none.jsonl"))
        lines = [line for line in err.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("找不到 RM3 擴展檔", lines[0])
        self.assertIn("qe rm3", lines[0])
        results = service.search(self.wands["query"], self.wands["qid"])
        self.assertEqual({c: r.status for c, r in results.items()}, dict.fromkeys(results, "ok"))
        r = results["rm3"]
        self.assertEqual((r.source, r.model, r.lam), ("即時", "bm25", 0.5))  # [qe] lambda_rm3
        orig, expansion = qe_adapter.RealB.rm3_expander(service.engine, cfg).expand(self.wands["query"])
        self.assertEqual((r.orig, r.expansion), (orig, expansion))  # 與 B 的 RM3Expander 相同
        self.assertEqual(r.query, qe_adapter.RealB.compose(orig, expansion, 0.5))
        self.assertEqual(results["rocchio"].source, "擴展檔")  # 其他擴展檔仍在：不受影響

    def test_missing_llm_shows_error_for_wands_query_without_calling(self) -> None:
        service, cfg, err = self.build(llm_expansion=str(self.tmp / "llm__none.jsonl"))
        lines = [line for line in err.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("找不到 LLM 擴展檔", lines[0])
        self.assertIn("--postprocess-only", lines[0])
        client = qe_adapter.RealB.mock_llm_client(fixture_path("llm", "mock_responses.json"))  # B 的 Mock（記錄 calls）
        adapter = qe_adapter.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)
        with self.assertRaises(qe_adapter.MissingExpansionError) as ctx:
            adapter.llm(self.wands["query"], self.wands["qid"])
        self.assertEqual(ctx.exception.kind, "missing")  # 與即時失敗（error／timeout）區分：重試無效
        for part in ("缺少 LLM 擴展檔", "llm__none.jsonl", "不即時呼叫 LLM", "qe llm-generate --postprocess-only"):
            self.assertIn(part, ctx.exception.message)
        self.assertEqual(client.calls, [])          # WANDS query 不改為即時呼叫（CONTRACTS §9-7）
        self.assertFalse(self.demo.exists())         # 也不寫 demo 快取
        # 自由輸入照常走即時（mock）
        self.assertEqual(adapter.llm("red sofa", None).source, "即時（Mock LLM）")
        self.assertEqual(len(client.calls), 1)

    def test_missing_llm_only_fails_llm_column(self) -> None:
        service, _, _ = self.build(llm_expansion=str(self.tmp / "llm__none.jsonl"))
        results = service.search(self.wands["query"], self.wands["qid"])
        self.assertEqual({c: r.status for c, r in results.items()},
                         {"bm25": "ok", "bm25f_b": "ok", "rocchio": "ok", "rm3": "ok", "llm": "missing"})
        self.assertIn("缺少 LLM 擴展檔", results["llm"].error)
        self.assertEqual(set(service.ndcg10(results, self.wands["qid"])), {"bm25", "bm25f_b", "rocchio", "rm3"})
        # 自由輸入（非 WANDS query）的 LLM 欄不受擴展檔影響
        self.assertEqual(service.column("llm", "comfy couch", None).status, "ok")

    def test_wands_query_missing_from_file_never_goes_live(self) -> None:
        """擴展檔存在但沒有這個 WANDS query：mock、live 都不即時呼叫，錯誤訊息與「檔案不存在」不同。"""
        partial = self.tmp / "llm__partial.jsonl"
        lines = fixture_path("expansions", "llm__fixture.jsonl").read_text(encoding="utf-8").splitlines()
        kept = [json.loads(line) for line in lines if line.strip()]
        absent = next(q for q in load_queries() if q["qid"] == str(kept[-1]["qid"]))
        partial.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in kept[:-1]) + "\n", encoding="utf-8")
        for llm in ("mock", "live"):
            with self.subTest(llm=llm):
                service, cfg, err = self.build(llm_expansion=str(partial), llm=llm)
                self.assertEqual(err, "")  # 檔案存在：啟動時不提示
                client = qe_adapter.RealB.mock_llm_client(fixture_path("llm", "mock_responses.json"))
                adapter = qe_adapter.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)
                with self.assertRaises(qe_adapter.MissingExpansionError) as ctx:
                    adapter.llm(absent["query"], absent["qid"])
                msg = ctx.exception.message
                self.assertEqual(ctx.exception.kind, "missing")
                self.assertIn(f"中沒有這個 query（qid {absent['qid']}「{absent['query']}」）", msg)
                self.assertNotIn("缺少 LLM 擴展檔", msg)
                self.assertIn("qe llm-generate --postprocess-only", msg)
                self.assertEqual(client.calls, [])
                self.assertFalse(self.demo.exists())
                rec = kept[0]  # 檔中有的 query 照常讀擴展檔
                self.assertEqual(adapter.llm(rec["query"], str(rec["qid"])).source, "擴展檔")
                results = service.search(absent["query"], absent["qid"])
                self.assertEqual(results["llm"].status, "missing")
                self.assertEqual(results["rocchio"].status, "ok")

    def test_both_missing_still_starts(self) -> None:
        service, _, err = self.build(rocchio_expansion=str(self.tmp / "r.jsonl"),
                                     llm_expansion=str(self.tmp / "l.jsonl"))
        self.assertEqual(len([line for line in err.splitlines() if line.strip()]), 2)
        self.assertEqual(service.qe.missing.keys(), {"rocchio", "llm"})
        service.warm_up()  # 啟動流程（warm_up 會跑第一個 WANDS query）不得 raise


@unittest.skipUnless(importlib.util.find_spec("qe_ir.expansion.prf") and importlib.util.find_spec("qe_ir.expansion.llm"),
                     "B 的 prf／qe／llm 尚未 merge 進 main（J2 時自動執行）")
class RealBTest(unittest.TestCase):
    """J2：`qe_impl = "b"` 以 B 的實作跑與 FakeB 相同的流程（fixture + stub 引擎 + Mock LLM）。"""

    def test_real_b_end_to_end(self) -> None:
        service = web.SearchService.from_config(stub_config(qe_impl="b"))
        self.assertIs(service.qe.b, qe_adapter.RealB)
        for q in load_queries():
            results = service.search(q["query"], q["qid"])
            for col in ("rocchio", "llm"):
                with self.subTest(qid=q["qid"], col=col):
                    r = results[col]
                    self.assertEqual((r.status, r.source), ("ok", "擴展檔"))
                    self.assertEqual(r.query, qe_adapter.RealB.compose(r.orig, r.expansion, r.lam))
        r = service.column("rocchio", "red velvet sofa", None)
        self.assertEqual(r.status, "ok")
        self.assertAlmostEqual(sum(r.expansion.values()), 1.0, places=5)
        r = service.column("llm", "red sofa", None)
        self.assertIn("couch", r.expansion)

    def test_real_b_failure_and_isolation(self) -> None:
        """B 的 MockLLMClient（failures）＋ B 的 expand_query_live_for_demo：失敗不寫、成功只寫 llm_demo。"""
        with tempfile.TemporaryDirectory() as tmp:
            demo = Path(tmp) / "llm_demo"
            cfg = stub_config(qe_impl="b", llm_demo_cache_dir=str(demo))
            service = web.SearchService.from_config(cfg)
            client = qe_adapter.RealB.mock_llm_client(fixture_path("llm", "mock_responses.json"),
                                                   failures={"red sofa": [TimeoutError("slow")]})
            adapter = qe_adapter.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)
            with self.assertRaises(qe_adapter.LiveLLMError) as ctx:
                adapter.llm("red sofa", None)
            self.assertEqual(ctx.exception.kind, "timeout")
            self.assertFalse(demo.exists() and any(demo.iterdir()))
            self.assertIn("couch", adapter.llm("red sofa", None).expansion)
            self.assertEqual(len(list(demo.iterdir())), 1)
            self.assertEqual([p for p in Path(tmp).rglob("*") if p.is_file() and p.parent != demo], [])


@unittest.skipUnless(importlib.util.find_spec("qe_ir.expansion.llm"), "B 的 llm 尚未 merge 進 main")
class DemoCacheReuseTest(unittest.TestCase):
    """`[demo] llm_reuse_cache`：自由輸入同一個 query 只呼叫一次 API，之後讀 demo 快取（key 同 B，用 B 的函式）。"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.demo = Path(tmp.name) / "llm_demo"

    def client(self, **failures):
        """B 的 MockLLMClient（記錄 calls），不呼叫 API。"""
        return qe_adapter.RealB.mock_llm_client(fixture_path("llm", "mock_responses.json"), failures=failures)

    def adapter(self, client, *, llm="live", model=None, prompt=None, **overrides):
        """qe_impl = "b"；live 模式注入 Mock client（不需 API key），可改 [llm] model 與 prompt 檔。"""
        cfg = stub_config(qe_impl="b", llm=llm, llm_demo_cache_dir=str(self.demo), **overrides)
        if model is not None:
            cfg.data["llm"]["model"] = model
        if prompt is not None:
            cfg.data["demo"]["llm_prompt"] = str(prompt)
        service = web.SearchService.from_config(cfg)
        return qe_adapter.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)

    def cache_files(self) -> list[Path]:
        return sorted(self.demo.glob("*.json")) if self.demo.exists() else []

    def test_second_submit_reuses_demo_cache(self) -> None:
        for llm in ("live", "mock"):
            with self.subTest(llm=llm):
                for f in self.cache_files():
                    f.unlink()
                client = self.client()
                adapter = self.adapter(client, llm=llm)
                first = adapter.llm("red sofa", None)
                self.assertEqual((len(client.calls), len(self.cache_files())), (1, 1))
                self.assertTrue(first.source.startswith("即時"))
                second = adapter.llm("red sofa", None)
                self.assertEqual(len(client.calls), 1)  # 第二次沒有呼叫 client
                self.assertEqual((second.orig, second.expansion), (first.orig, first.expansion))
                self.assertTrue(second.source.startswith("demo 快取"))
                self.assertIn("couch", second.expansion)
                # 新的 adapter（例如重新啟動 demo）同樣命中
                other = self.client()
                self.assertTrue(self.adapter(other, llm=llm).llm("red sofa", None).source.startswith("demo 快取"))
                self.assertEqual(other.calls, [])

    def test_key_matches_b_live_function(self) -> None:
        """B 的 expand_query_live_for_demo 寫入的快取，RealB.load_demo_cache 以相同參數讀得到、結果一致。"""
        kwargs = {"model": "m1", "prompt_template": "Expand: {query}", "prompt_ver": "v1",
                  "demo_cache_dir": self.demo, "params": {"temperature": 0.0}, "keywords_weight": 0.6}
        from qe_ir.expansion.llm import expand_query_live_for_demo

        live = expand_query_live_for_demo("red sofa", self.client(), max_retries=0, **kwargs)
        hit = qe_adapter.RealB.load_demo_cache("red sofa", max_retries=0, **kwargs)
        for key in ("qid", "query", "orig", "expansion", "raw"):
            self.assertEqual(hit[key], live[key])
        self.assertEqual({k: v for k, v in hit["meta"].items() if k != "ts"},
                         {k: v for k, v in live["meta"].items() if k != "ts"})
        # model、prompt、參數或 query 任一不同 → 未命中
        for change in ({"model": "m2"}, {"prompt_template": "Other: {query}"}, {"params": {"temperature": 0.5}}):
            with self.subTest(change=change):
                self.assertIsNone(qe_adapter.RealB.load_demo_cache("red sofa", **{**kwargs, **change}))
        self.assertIsNone(qe_adapter.RealB.load_demo_cache("blue sofa", **kwargs))

    def test_different_model_or_prompt_is_a_miss(self) -> None:
        client = self.client()
        self.adapter(client, model="model-a").llm("red sofa", None)
        self.adapter(client, model="model-b").llm("red sofa", None)
        self.assertEqual(len(client.calls), 2)
        prompt = self.demo.parent / "v2_prompt.txt"
        prompt.write_text("# prompt_ver: v2\nList synonyms for: {query}\n", encoding="utf-8")
        exp = self.adapter(client, model="model-b", prompt=prompt).llm("red sofa", None)
        self.assertEqual((len(client.calls), exp.source), (3, "即時 LLM"))
        self.assertEqual(len(self.cache_files()), 3)
        self.assertEqual(self.adapter(client, model="model-a").llm("red sofa", None).source, "demo 快取")
        self.assertEqual(len(client.calls), 3)

    def test_reuse_disabled_calls_every_time(self) -> None:
        client = self.client()
        adapter = self.adapter(client, llm_reuse_cache=False)
        for _ in range(3):
            self.assertEqual(adapter.llm("red sofa", None).source, "即時 LLM")
        self.assertEqual(len(client.calls), 3)
        self.assertEqual(len(self.cache_files()), 1)  # 仍照舊寫入（同 key 覆寫）
        with self.assertRaises(ConfigError):
            self.adapter(client, llm_reuse_cache="yes")

    def test_corrupt_cache_is_a_miss(self) -> None:
        client = self.client()
        adapter = self.adapter(client)
        first = adapter.llm("red sofa", None)
        [path] = self.cache_files()
        for broken in ("{not json", json.dumps({"model": "x"}), ""):
            with self.subTest(broken=broken):
                path.write_text(broken, encoding="utf-8")
                calls = len(client.calls)
                exp = adapter.llm("red sofa", None)
                self.assertEqual((len(client.calls), exp.source), (calls + 1, "即時 LLM"))
                self.assertEqual(exp.expansion, first.expansion)
                self.assertEqual(adapter.llm("red sofa", None).source, "demo 快取")  # 即時成功後覆寫，恢復命中

    def test_failure_writes_nothing_then_retry_goes_live(self) -> None:
        client = self.client(**{"red sofa": [TimeoutError("slow")]})
        adapter = self.adapter(client)
        with self.assertRaises(qe_adapter.LiveLLMError):
            adapter.llm("red sofa", None)
        self.assertEqual(self.cache_files(), [])
        self.assertEqual(adapter.llm("red sofa", None).source, "即時 LLM")
        self.assertEqual((len(client.calls), adapter.llm("red sofa", None).source), (2, "demo 快取"))

    def test_wands_query_never_reads_demo_cache(self) -> None:
        """WANDS query 一律讀擴展檔：即使 demo 快取有同文字的紀錄，也不使用、不呼叫。"""
        client = self.client()
        adapter = self.adapter(client, llm="mock")
        adapter.llm("red sofa", None)
        self.assertEqual(adapter.llm("red sofa", "0").source, "擴展檔")
        with contextlib.redirect_stderr(io.StringIO()):  # 啟動提示「找不到 LLM 擴展檔」
            missing = self.adapter(client, llm="mock", llm_expansion=str(self.demo.parent / "none.jsonl"))
        with self.assertRaises(qe_adapter.MissingExpansionError):
            missing.llm("red sofa", "0")
        self.assertEqual(len(client.calls), 1)

    def test_free_text_is_normalized(self) -> None:
        """`Red Sofa` 與 ` red  sofa ` 正規化後相同：命中同一份快取，送給 LLM 的也是正規化後的文字。"""
        client = self.client()
        adapter = self.adapter(client)
        first = adapter.llm("Red Sofa", None)
        second = adapter.llm(" red  sofa ", None)
        self.assertEqual((len(client.calls), first.source, second.source), (1, "即時 LLM", "demo 快取"))
        self.assertEqual(second.expansion, first.expansion)
        prompt = client.calls[0][1]
        self.assertIn("red sofa", prompt)
        self.assertNotIn("Red Sofa", prompt)
        self.assertEqual(len(self.cache_files()), 1)

    def test_fake_b_round_trip(self) -> None:
        client = qe_adapter.FakeB.mock_llm_client(fixture_path("llm", "mock_responses.json"))
        cfg = stub_config(llm_demo_cache_dir=str(self.demo))
        service = web.SearchService.from_config(cfg)
        adapter = qe_adapter.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)
        first = adapter.llm("red sofa", None)
        second = adapter.llm("red sofa", None)
        self.assertEqual((len(client.calls), first.source, second.source),
                         (1, "即時（Mock LLM）", "demo 快取（Mock LLM）"))
        self.assertEqual(second.expansion, first.expansion)


@unittest.skipUnless(importlib.util.find_spec("qe_ir.expansion.llm"), "B 的 llm 尚未 merge 進 main")
class LiveSetupTest(unittest.TestCase):
    """預設 llm = "live"：缺 API key／缺 openai 套件 → 設定問題（kind = "config"），只影響未快取的自由輸入。"""

    NO_KEY = {"LLM_API_KEY": ""}  # B 的 resolve_api_key：環境變數為空 → 找 [llm] api_key（config.toml 沒有）→ 缺 key

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.demo = Path(tmp.name) / "llm_demo"

    def adapter(self, client=None, **overrides):
        cfg = stub_config(qe_impl="b", llm="live", llm_demo_cache_dir=str(self.demo), **overrides)
        service = web.SearchService.from_config(cfg)
        return qe_adapter.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)

    def test_missing_key_is_a_setup_error(self) -> None:
        with mock.patch.dict(os.environ, self.NO_KEY):
            with self.assertRaises(qe_adapter.LLMSetupError) as ctx:
                qe_adapter.RealB.live_llm_client(stub_config(), 5.0)
            self.assertEqual(ctx.exception.kind, "config")
            self.assertIn("未設定 API key", ctx.exception.message)
            self.assertIn("LLM_API_KEY", ctx.exception.message)
            self.assertIn("README", ctx.exception.message)
            adapter = self.adapter()
            with self.assertRaises(qe_adapter.LLMSetupError):
                adapter.llm("blue chair", None)
            self.assertEqual(adapter.llm("red sofa", "0").source, "擴展檔")  # WANDS query 不受影響
        self.assertFalse(self.demo.exists() and any(self.demo.iterdir()))  # 失敗不寫快取

    def test_missing_package_is_a_setup_error(self) -> None:
        with mock.patch.object(qe_adapter, "_has_openai", return_value=False), \
                mock.patch.dict(os.environ, {"LLM_API_KEY": "test-key"}):
            with self.assertRaises(qe_adapter.LLMSetupError) as ctx:
                self.adapter().llm("blue chair", None)
        self.assertEqual(ctx.exception.kind, "config")
        self.assertIn("openai", ctx.exception.message)

    def test_cached_free_text_works_without_key(self) -> None:
        """demo 快取命中時不需要 client：沒有 key 也能顯示查過的 query。"""
        mock_client = qe_adapter.RealB.mock_llm_client(fixture_path("llm", "mock_responses.json"))
        self.adapter(mock_client).llm("red sofa", None)
        with mock.patch.dict(os.environ, self.NO_KEY):
            self.assertEqual(self.adapter().llm("Red Sofa", None).source, "demo 快取")

    def test_test_suite_never_builds_real_client(self) -> None:
        """正式 config 是 live，但測試的設定一律是 mock；即使有 key，整個查詢流程也不建立真實的 client。"""
        self.assertEqual(web.load_settings(web.demo_config(use_local=False)).llm, "live")
        self.assertEqual(web.load_settings(stub_config()).llm, "mock")
        with mock.patch("qe_ir.expansion.llm.OpenAICompatClient") as real, \
                mock.patch.dict(os.environ, {"LLM_API_KEY": "test-key"}):
            for impl in ("fake", "b"):
                with tempfile.TemporaryDirectory() as tmp:
                    service = web.SearchService.from_config(
                        stub_config(qe_impl=impl, llm_demo_cache_dir=str(Path(tmp) / "llm_demo")))
                    for text, qid in (("red sofa", "0"), ("Blue Velvet Chair", None), ("red sofa", None)):
                        with self.subTest(impl=impl, text=text, qid=qid):
                            self.assertEqual(service.search(text, qid)["llm"].status, "ok")
        real.assert_not_called()


if __name__ == "__main__":
    unittest.main()
