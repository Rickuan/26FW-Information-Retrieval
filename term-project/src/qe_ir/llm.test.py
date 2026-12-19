"""Unit tests for `qe_ir.llm` (T05-01)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir.config import Config
from qe_ir.llm import (
    CachedLLMClient,
    DiskCache,
    MockLLMClient,
    cache_key,
    ensure_not_demo_cache,
    extract_prompt_ver,
    generate_batch,
    load_prompt_template,
    render_prompt,
    resolve_api_key,
)
from qe_ir.testing import fixture_path, load_queries


class CacheKeyAndGuardTest(unittest.TestCase):
    def test_cache_key_is_order_independent(self) -> None:
        k1 = cache_key("m", "p", {"a": 1, "b": 2})
        k2 = cache_key("m", "p", {"b": 2, "a": 1})
        k3 = cache_key("m2", "p", {"a": 1, "b": 2})
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, k3)

    def test_ensure_not_demo_cache_blocks_llm_demo(self) -> None:
        with self.assertRaises(ValueError):
            ensure_not_demo_cache("output/cache/llm_demo")
        with self.assertRaises(ValueError):
            DiskCache("output/cache/llm_demo")
        # Formal dir is allowed
        cache = DiskCache("output/cache/llm")
        self.assertEqual(cache.cache_dir, Path("output/cache/llm"))


class ResolveApiKeyTest(unittest.TestCase):
    def test_prefers_env_over_local_fallback(self) -> None:
        cfg = Config({"llm": {"api_key_env": "MY_KEY", "api_key": "fallback"}})
        self.assertEqual(resolve_api_key(cfg, environ={"MY_KEY": "from-env"}), "from-env")
        self.assertEqual(resolve_api_key(cfg, environ={}), "fallback")

    def test_raises_when_missing(self) -> None:
        cfg = Config({"llm": {"api_key_env": "MY_KEY"}})
        with self.assertRaises(RuntimeError):
            resolve_api_key(cfg, environ={})


class CachedLLMClientTest(unittest.TestCase):
    def test_hits_disk_cache_and_omits_api_key(self) -> None:
        mock = MockLLMClient.from_fixture(fixture_path("llm", "mock_responses.json"))
        with tempfile.TemporaryDirectory() as tmp:
            cache = DiskCache(Path(tmp) / "llm")
            client = CachedLLMClient(mock, cache, max_retries=1, rate_limit_rpm=0)

            r1, hit1 = client.generate("mock", "red sofa", {"temperature": 0.0})
            r2, hit2 = client.generate("mock", "red sofa", {"temperature": 0.0})

            self.assertFalse(hit1)
            self.assertTrue(hit2)
            self.assertEqual(len(mock.calls), 1)
            self.assertEqual(r1.text, r2.text)
            self.assertIn("crimson couch", r1.text)

            raw_json = next((Path(tmp) / "llm").glob("*.json")).read_text(encoding="utf-8")
            parsed = json.loads(raw_json)
            self.assertNotIn("api_key", parsed)

    def test_retries_with_exponential_backoff(self) -> None:
        sleeps: list[float] = []
        mock = MockLLMClient(
            responses={"red sofa": "crimson couch"},
            failures={"red sofa": [RuntimeError("429"), TimeoutError("timeout")]},
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache = DiskCache(Path(tmp) / "llm")
            client = CachedLLMClient(
                mock,
                cache,
                max_retries=2,
                backoff_base=0.5,
                sleep_fn=sleeps.append,
            )
            resp, hit = client.generate("mock", "red sofa", {"temperature": 0.0})
            self.assertFalse(hit)
            self.assertEqual(resp.text, "crimson couch")
            self.assertEqual(len(mock.calls), 3)
            self.assertEqual(sleeps, [0.5, 1.0])

    def test_rate_limiter_sleeps_between_calls(self) -> None:
        now = [0.0]
        sleeps: list[float] = []

        def clock() -> float:
            return now[0]

        def sleep(dt: float) -> None:
            sleeps.append(dt)
            now[0] += dt

        mock = MockLLMClient(default_response="ok")
        with tempfile.TemporaryDirectory() as tmp:
            cache = DiskCache(Path(tmp) / "llm")
            client = CachedLLMClient(
                mock,
                cache,
                rate_limit_rpm=30,  # 2s min interval
                sleep_fn=sleep,
                clock_fn=clock,
            )
            client.generate("mock", "q1", {})
            now[0] += 0.5
            client.generate("mock", "q2", {})
            self.assertEqual(sleeps, [1.5])


class PromptAndBatchTest(unittest.TestCase):
    def test_prompt_v1_template_has_version_and_no_fixture_leak(self) -> None:
        prompt_path = Path(__file__).resolve().parents[1] / "prompts" / "v1_qe_expand.txt"
        tpl = load_prompt_template(prompt_path)
        self.assertEqual(extract_prompt_ver(tpl), "v1")
        for row in load_queries():
            self.assertNotIn(row["query"].lower(), tpl.lower())
        rendered = render_prompt(tpl, "wooden coffee table")
        self.assertIn("wooden coffee table", rendered)
        self.assertNotIn("# prompt_ver:", rendered)

    def test_batch_dry_run_and_resume_with_failure_log(self) -> None:
        queries = load_queries()
        tpl = "# prompt_ver: v1\nExpand: {query}"
        mock = MockLLMClient.from_fixture(
            fixture_path("llm", "mock_responses.json"),
            failures={"wall clock": [RuntimeError("boom")]},
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache = DiskCache(Path(tmp) / "llm")
            client = CachedLLMClient(mock, cache, max_retries=0)
            fail_log = Path(tmp) / "failures.jsonl"

            dry = generate_batch(
                queries,
                client,
                model="mock",
                prompt_template=tpl,
                params={"temperature": 0.0},
                dry_run=True,
                est_cost_per_1k_tokens=0.002,
            )
            self.assertEqual(dry.total, len(queries))
            self.assertEqual(dry.pending, len(queries))
            self.assertEqual(dry.generated, 0)
            self.assertGreater(dry.estimated_cost_usd, 0.0)
            self.assertEqual(len(mock.calls), 0)

            res1 = generate_batch(
                queries,
                client,
                model="mock",
                prompt_template=tpl,
                params={"temperature": 0.0},
                max_budget_usd=1.0,
                failure_log_path=fail_log,
            )
            self.assertEqual(res1.generated, len(queries) - 1)
            self.assertEqual(len(res1.failures), 1)
            self.assertEqual(res1.failures[0]["qid"], "12")
            self.assertTrue(fail_log.is_file())

            # Resume: only the failed query should be retried
            mock.calls.clear()
            res2 = generate_batch(
                queries,
                client,
                model="mock",
                prompt_template=tpl,
                params={"temperature": 0.0},
                max_budget_usd=1.0,
            )
            self.assertEqual(res2.cache_hits, len(queries) - 1)
            self.assertEqual(res2.pending, 1)
            self.assertEqual(res2.generated, 1)
            self.assertEqual(len(res2.failures), 0)
            self.assertEqual(len(mock.calls), 1)

    def test_batch_stops_when_estimated_cost_exceeds_budget(self) -> None:
        queries = load_queries()
        tpl = "# prompt_ver: v1\nExpand: {query}"
        mock = MockLLMClient(default_response="ok")
        with tempfile.TemporaryDirectory() as tmp:
            client = CachedLLMClient(mock, DiskCache(Path(tmp) / "llm"))
            res = generate_batch(
                queries,
                client,
                model="mock",
                prompt_template=tpl,
                max_budget_usd=0.0,
                est_cost_per_1k_tokens=0.01,
            )
            self.assertTrue(res.stopped_for_budget)
            self.assertEqual(res.generated, 0)
            self.assertEqual(len(mock.calls), 0)


if __name__ == "__main__":
    unittest.main()
