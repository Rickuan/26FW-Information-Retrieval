"""`qe_ir/demo_qe.py` 測試（T03-01）：轉接層的暫代品（FakeB）、`QEAdapter`、B 的實作（RealB，B merge 後執行）。"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir import demo_qe, web
from qe_ir.config import ConfigError
from qe_ir.testing import fixture_path, load_expansions, load_queries


_TMP = tempfile.TemporaryDirectory()
DEMO_CACHE = Path(_TMP.name) / "cache" / "llm_demo"  # 測試的 demo 快取（不碰 output/cache/）


def stub_config(**overrides):
    """config.toml（不讀本機覆寫）+ stub 引擎 + 暫存的 demo 快取 + 指定的 `[demo]` 覆寫。"""
    return web.demo_config({"engine": "stub", "llm_demo_cache_dir": str(DEMO_CACHE), **overrides}, use_local=False)


class FakeBTest(unittest.TestCase):
    """暫代品與 B 分支 38526d2 的 compose／load_expansions_jsonl 行為一致（邊界條件）。"""

    def test_compose(self) -> None:
        c = demo_qe.FakeB.compose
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
                demo_qe.FakeB.load_expansions_jsonl(demo)
            path = Path(tmp) / "x.jsonl"
            path.write_text(json.dumps(good) + "\n\n", encoding="utf-8")
            self.assertEqual(len(demo_qe.FakeB.load_expansions_jsonl(path, expected_analyzer_ver="v1")), 1)
            with self.assertRaises(ValueError):
                demo_qe.FakeB.load_expansions_jsonl(path, expected_analyzer_ver="v2")
            path.write_text(json.dumps({**good, "qid": None}) + "\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                demo_qe.FakeB.load_expansions_jsonl(path)

    def test_mock_client_and_live_record(self) -> None:
        client = demo_qe.FakeB.mock_llm_client(fixture_path("llm", "mock_responses.json"))
        rec = demo_qe.FakeB.expand_query_live_for_demo("red sofa", client, model="mock", prompt_template="{query}",
                                                    demo_cache_dir=DEMO_CACHE)
        expected = {e["query"]: e for e in load_expansions("llm")}["red sofa"]
        self.assertEqual((rec["qid"], rec["raw"]), (None, expected["raw"]))
        for key in ("orig", "expansion"):
            self.assertEqual(rec[key].keys(), expected[key].keys())
            self.assertAlmostEqual(sum(rec[key].values()), 1.0)
        rec = demo_qe.FakeB.expand_query_live_for_demo("ottoman", client, model="mock", prompt_template="{query}",
                                                    demo_cache_dir=DEMO_CACHE)
        self.assertEqual(rec["expansion"], {})  # 沒有固定回應 → 空擴展（compose 退回 orig）


class APITimeoutError(Exception):
    """模擬 openai.APITimeoutError（名稱含 Timeout）。"""


class LiveFailureTest(unittest.TestCase):
    def test_describe_failure(self) -> None:
        self.assertEqual(demo_qe.describe_failure(TimeoutError("slow")).kind, "timeout")
        self.assertEqual(demo_qe.describe_failure(APITimeoutError("x")).kind, "timeout")
        err = demo_qe.describe_failure(RuntimeError("bad key sk-SECRET in header"), ("sk-SECRET",))
        self.assertEqual((err.kind, err.message), ("error", "RuntimeError: bad key *** in header"))
        self.assertTrue(demo_qe.describe_failure(ValueError("x" * 500)).message.endswith("…"))
        self.assertEqual(demo_qe.describe_failure(KeyError()).message, "KeyError")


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
        return demo_qe.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)

    def mock(self, **failures):
        return demo_qe.FakeB.mock_llm_client(fixture_path("llm", "mock_responses.json"), failures=failures)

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
                with self.assertRaises(demo_qe.LiveLLMError) as ctx:
                    self.adapter(self.mock(**{"red sofa": [exc]})).llm("red sofa", None)
                self.assertEqual(ctx.exception.kind, kind)
                self.assertEqual(self.files(), [Path("cache/llm/existing.json")])

    def test_retry_after_failure_succeeds(self) -> None:
        adapter = self.adapter(self.mock(**{"red sofa": [TimeoutError("slow")]}))
        with self.assertRaises(demo_qe.LiveLLMError):
            adapter.llm("red sofa", None)
        self.assertIn("couch", adapter.llm("red sofa", None).expansion)  # 再試一次（Mock 只失敗一次）

    def test_wands_query_never_calls_llm(self) -> None:
        client = self.mock(**{"red sofa": [TimeoutError("slow")]})
        exp = self.adapter(client).llm("red sofa", "0")
        self.assertEqual((exp.source, client.calls), ("擴展檔", []))
        self.assertEqual(self.files(), [Path("cache/llm/existing.json")])

    def test_live_without_b_is_an_llm_error(self) -> None:
        with self.assertRaises(demo_qe.LiveLLMError) as ctx:
            self.adapter(llm="live").llm("red sofa", None)
        self.assertIn("沒有即時 LLM", ctx.exception.message)
        self.assertEqual(self.files(), [Path("cache/llm/existing.json")])

    def test_demo_dir_must_be_llm_demo(self) -> None:
        with self.assertRaises(ValueError):
            self.adapter(llm_demo_cache_dir=str(self.formal))
        with self.assertRaises(ValueError):
            demo_qe.FakeB.expand_query_live_for_demo("red sofa", self.mock(), model="m", prompt_template="{query}",
                                                    demo_cache_dir=self.formal)
        self.assertEqual(self.files(), [Path("cache/llm/existing.json")])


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
        self.assertEqual(self.qe.lam("rocchio"), (0.6, True))  # config.toml [qe] lambda_rocchio（D-20）
        cfg = stub_config()
        del cfg.data["qe"]["lambda_rocchio"]  # 缺值時 fallback 到 DEFAULT_LAMBDA
        qe = demo_qe.QEAdapter(self.service.engine, cfg, web.load_settings(cfg))
        self.assertEqual(qe.lam("rocchio"), (demo_qe.DEFAULT_LAMBDA, False))

    def test_qe_column_scores_composed_query_with_bm25(self) -> None:
        r = self.service.column("rocchio", "red sofa", "0")
        rec = {e["qid"]: e for e in load_expansions("rocchio")}["0"]
        final = demo_qe.FakeB.compose(rec["orig"], rec["expansion"], 0.6)  # config.toml lambda_rocchio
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


@unittest.skipUnless(importlib.util.find_spec("qe_ir.prf") and importlib.util.find_spec("qe_ir.llm"),
                     "B 的 prf／qe／llm 尚未 merge 進 main（J2 時自動執行）")
class RealBTest(unittest.TestCase):
    """J2：`qe_impl = "b"` 以 B 的實作跑與 FakeB 相同的流程（fixture + stub 引擎 + Mock LLM）。"""

    def test_real_b_end_to_end(self) -> None:
        service = web.SearchService.from_config(stub_config(qe_impl="b"))
        self.assertIs(service.qe.b, demo_qe.RealB)
        for q in load_queries():
            results = service.search(q["query"], q["qid"])
            for col in ("rocchio", "llm"):
                with self.subTest(qid=q["qid"], col=col):
                    r = results[col]
                    self.assertEqual((r.status, r.source), ("ok", "擴展檔"))
                    self.assertEqual(r.query, demo_qe.RealB.compose(r.orig, r.expansion, r.lam))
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
            client = demo_qe.RealB.mock_llm_client(fixture_path("llm", "mock_responses.json"),
                                                   failures={"red sofa": [TimeoutError("slow")]})
            adapter = demo_qe.QEAdapter(service.engine, cfg, web.load_settings(cfg), llm_client=client)
            with self.assertRaises(demo_qe.LiveLLMError) as ctx:
                adapter.llm("red sofa", None)
            self.assertEqual(ctx.exception.kind, "timeout")
            self.assertFalse(demo.exists() and any(demo.iterdir()))
            self.assertIn("couch", adapter.llm("red sofa", None).expansion)
            self.assertEqual(len(list(demo.iterdir())), 1)
            self.assertEqual([p for p in Path(tmp).rglob("*") if p.is_file() and p.parent != demo], [])


if __name__ == "__main__":
    unittest.main()
