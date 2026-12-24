"""`qe_ir/experiments/reproduce.py` 測試（T08-02）：fixture 原始檔 → 暫存目錄，只用 fixture 與 Mock LLM 回應。"""

from __future__ import annotations

import argparse
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.evaluation import evaluate as ev
from qe_ir.expansion import qe as qe_mod
from qe_ir.experiments import rank_experiments as rx
from qe_ir.experiments import reproduce as rp
from qe_ir.experiments import runs as runs_mod
from qe_ir.core.config import Config
from qe_ir.expansion.llm import DiskCache, LLMResponse, cache_key, render_prompt
from qe_ir.core.testing import test_config


def make_cfg(tmp: Path, **sections) -> Config:
    """fixture 原始檔、所有產物寫到 tmp；`[data] raw_blob_sha1` 改為 fixture 原始檔的值。"""
    base = test_config()
    data = copy.deepcopy(base.data)
    raw = base.path("paths", "fixtures_dir") / "raw"
    over = {
        "data": {"raw_dir": str(raw), "processed_dir": str(tmp / "processed"),
                 "raw_blob_sha1": {n: rp.git_blob_sha1(raw / n) for n in rp.RAW_FILES}},
        "index": {"dir": str(tmp / "indexes")},
        "paths": {"runs_dir": str(tmp / "runs"), "results_report": str(tmp / "docs" / "results.md")},
        "qe": {"expansion_dir": str(tmp / "expansions"), "llm_cache_dir": str(tmp / "cache" / "llm"),
               "llm_demo_cache_dir": str(tmp / "cache" / "llm_demo")},
        "eval": {"eval_dir": str(tmp / "eval")},
    }
    for layer in (over, sections):
        for sec, kv in layer.items():
            data.setdefault(sec, {}).update(kv)
    return Config(data, base.root)


def write_fixture_cache(cfg: Config, skip: int = 0) -> int:
    """以 Mock LLM 的固定回應寫出正式快取（key 同 B 的算法）；`skip` 個 query 不寫。回傳寫入筆數。"""
    from qe_ir.data import wands

    s = rp.llm_settings(cfg)
    mock_resp = json.loads((cfg.path("paths", "fixtures_dir") / "llm" / "mock_responses.json")
                           .read_text(encoding="utf-8"))["responses"]
    queries = wands.build_queries(wands.read_raw(cfg.path("data", "raw_dir") / "query.csv"))
    cache = DiskCache(s["cache_dir"])
    for q in queries[skip:]:
        prompt = render_prompt(s["template"], q["query"])
        cache.put(cache_key(s["model"], prompt, s["params"]), s["model"], prompt, s["params"],
                  LLMResponse(text=mock_resp[q["query"]], model=s["model"]))
    return len(queries) - skip


def _no_api():
    """任何 LLM client 一被建立就失敗；清除 API key 環境變數。"""
    boom = mock.Mock(side_effect=AssertionError("reproduce 不得建立 LLM client"))
    env = {k: v for k, v in os.environ.items() if k != "LLM_API_KEY"}
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch("qe_ir.expansion.llm.OpenAICompatClient", boom))
    stack.enter_context(mock.patch("qe_ir.expansion.qe.OpenAICompatClient", boom))
    stack.enter_context(mock.patch.dict(os.environ, env, clear=True))
    return stack, boom


def _records(path: Path) -> list[dict]:
    """擴展檔的紀錄（忽略 meta.ts）。"""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        rec["meta"].pop("ts", None)
        out.append(rec)
    return out


class EndToEndTest(unittest.TestCase):
    """跑一次完整流程，後續測試共用其產物。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.cfg = make_cfg(cls.tmp)
        write_fixture_cache(cls.cfg)
        demo = cls.tmp / "cache" / "llm_demo"
        demo.mkdir(parents=True)
        (demo / "sentinel.json").write_text("{}", encoding="utf-8")
        cls.log: list[str] = []
        stack, cls.boom = _no_api()
        with stack:
            rp.reproduce(cls.cfg, log=cls.log.append)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_outputs(self) -> None:
        names = {p.stem for p in (self.tmp / "runs").glob("*.trec")}
        self.assertEqual(names, {*rx.model_runs(self.cfg), *rx.qe_runs(self.cfg)})
        self.assertEqual(len(list((self.tmp / "expansions").glob("*.jsonl"))), 3)
        for f in ("metrics.csv", "per_query.csv", "summary.md", "tables/results.csv", "tables/results.md"):
            self.assertTrue((self.tmp / "eval" / f).is_file(), f)
        self.assertEqual((self.tmp / "docs" / "results.md").read_text(encoding="utf-8"),
                         (self.tmp / "eval" / "tables" / "results.md").read_text(encoding="utf-8"))
        headers = [m.split("]")[0] + "]" for m in self.log if m.startswith("[")]
        self.assertEqual(headers, [f"[{i}/{rp.STEPS}]" for i in range(rp.STEPS + 1)])  # 步驟依序
        self.assertTrue(any(m.startswith("完成") for m in self.log))

    def test_zero_api_and_demo_cache_untouched(self) -> None:
        self.boom.assert_not_called()
        self.assertEqual([p.name for p in (self.tmp / "cache" / "llm_demo").iterdir()], ["sentinel.json"])
        src = Path(rp.__file__).read_text(encoding="utf-8")
        for banned in ("OpenAICompatClient", "CachedLLMClient", "generate_batch", "llm_demo_cache_dir",
                       "qe_ir.demo", "qe_adapter", "resolve_api_key"):
            self.assertFalse(banned in src, banned)

    def test_rerun_skips_and_force(self) -> None:
        log: list[str] = []
        rp.reproduce(self.cfg, log=log.append)
        skipped = [m for m in log if "[跳過]" in m]
        self.assertEqual(len(skipped), 1 + 4)  # 索引 + 4 個排序模型 run
        log = []
        rp.reproduce(self.cfg, force=True, log=log.append)
        self.assertFalse(any("[跳過]" in m for m in log))
        self.assertTrue(any("強制重建" in m for m in log))

    def test_results_table_is_reproducible(self) -> None:
        before = (self.tmp / "docs" / "results.md").read_bytes()
        rp.reproduce(self.cfg, log=lambda _m: None)
        self.assertEqual((self.tmp / "docs" / "results.md").read_bytes(), before)

    def test_matches_cli(self) -> None:
        """步驟 4～6 與 `qe rocchio`／`rm3`／`llm-generate --postprocess-only`／`run`、`eval` CLI 的輸出相同。"""
        cli = self.tmp / "cli"
        quiet = contextlib.redirect_stdout(io.StringIO())
        with mock.patch("qe_ir.expansion.qe.get_config", return_value=self.cfg), mock.patch(
                "qe_ir.core.config.get_config", return_value=self.cfg), quiet:
            p = argparse.ArgumentParser()
            qe_mod.add_arguments(p)
            for method in ("rocchio", "rm3"):
                out = cli / f"{method}.jsonl"
                self.assertEqual(qe_mod.run(p.parse_args([method, "--output", str(out)])), 0)
                self.assertEqual(_records(out), _records(rp.expansion_path(self.cfg, method)))
            out = cli / "llm.jsonl"
            self.assertEqual(qe_mod.run(p.parse_args(["llm-generate", "--postprocess-only", "--output", str(out)])), 0)
            self.assertEqual(_records(out), _records(rp.expansion_path(self.cfg, "llm")))
            for name in rx.qe_runs(self.cfg):
                method = rx.qe_method(name)
                args = p.parse_args(["run", "--expansions", str(rp.expansion_path(self.cfg, method)),
                                     "--run-name", name, "--lambda", str(rx.qe_lambda(self.cfg, method)),
                                     "--runs-dir", str(cli / "runs")])
                self.assertEqual(qe_mod.run(args), 0)
                self.assertEqual((cli / "runs" / f"{name}.trec").read_bytes(),
                                 (self.tmp / "runs" / f"{name}.trec").read_bytes())
            eval_args = argparse.Namespace(runs=None, qrels=None, baseline=None, out_dir=str(cli / "eval"),
                                           grade_map=None, sig_test=None, mtc=None, condensed=False,
                                           bootstrap=False, fixture=False)
            self.assertEqual(ev.run(eval_args), 0)
        for f in ("metrics.csv", "per_query.csv", "summary.md"):
            self.assertEqual((cli / "eval" / f).read_bytes(), (self.tmp / "eval" / f).read_bytes(), f)


class StopTest(unittest.TestCase):
    """失敗時停止，訊息說明原因與修正方式。"""

    def _fail(self, cfg: Config, step: str) -> rp.StepError:
        with self.assertRaises(rp.StepError) as cm:
            rp.reproduce(cfg, log=lambda _m: None)
        self.assertTrue(cm.exception.step.startswith(step), cm.exception.step)
        self.assertTrue(cm.exception.fix)
        return cm.exception

    def test_missing_raw_stops_before_any_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(Path(tmp), data={"raw_dir": str(Path(tmp) / "no-raw")})
            err = self._fail(cfg, "0")
            self.assertIn("README", err.fix)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), [])

    def test_hash_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(Path(tmp))
            cfg.data["data"]["raw_blob_sha1"]["query.csv"] = "0" * 40
            self.assertIn("SHA-1", self._fail(cfg, "0").reason)

    def test_missing_cache_entry_stops_before_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(Path(tmp))
            n = write_fixture_cache(cfg, skip=1)
            err = self._fail(cfg, "0")
            self.assertIn(f"缺 1/{n + 1} 筆", err.reason)
            self.assertIn("[qe] llm_cache_dir", err.reason)
            self.assertIn("README「重現」", err.fix)
            self.assertNotIn("checkout", err.reason + err.fix)
            self.assertFalse((Path(tmp) / "indexes").exists())

    def test_missing_cache_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("缺 4/4 筆", self._fail(make_cfg(Path(tmp)), "0").reason)

    def test_demo_cache_path_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(Path(tmp), qe={"llm_cache_dir": str(Path(tmp) / "cache" / "llm_demo")})
            self.assertIn("demo", self._fail(cfg, "0").reason)

    def test_check_only_and_cli_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = make_cfg(Path(tmp))
            write_fixture_cache(cfg)
            rp.reproduce(cfg, check_only=True, log=lambda _m: None)
            self.assertFalse((Path(tmp) / "processed").exists())
            err = io.StringIO()
            with mock.patch("qe_ir.core.config.load_config", return_value=make_cfg(Path(tmp) / "x")), \
                    contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rp.run(argparse.Namespace(force=False, check=True)), 1)
            self.assertIn("原因", err.getvalue())

    def test_git_blob_sha1_matches_git(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "f.txt"
            p.write_bytes(b"hello\n")
            self.assertEqual(rp.git_blob_sha1(p), "ce013625030ba8dba906f756967f9e9ca394464a")  # git hash-object


if __name__ == "__main__":
    unittest.main()
