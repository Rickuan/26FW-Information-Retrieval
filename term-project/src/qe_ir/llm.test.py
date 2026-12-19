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
    resolve_api_key,
)
from qe_ir.testing import fixture_path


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


if __name__ == "__main__":
    unittest.main()
