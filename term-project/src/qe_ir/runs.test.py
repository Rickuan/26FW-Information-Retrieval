"""`qe_ir/runs.py` 單元測試：TREC run 讀寫、格式驗證、§5 排序、meta（T00-04）。"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir import api, runs
from qe_ir.testing import fixture_path, load_queries, reference_engine, test_config

NAME = "fixture__bm25__none__base"
GIT = {"commit": "0" * 40, "dirty": False}


class RunIOTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_round_trip_and_sort(self) -> None:
        results = {"7": [("21", 1.0), ("100", 1.0), ("3", 2.5)], "12": [("5", 0.1)], "0": []}
        path = runs.write_run(runs.run_path(self.dir, NAME), results, NAME, depth=1000)
        self.assertEqual(path.name, f"{NAME}.trec")
        lines = path.read_text(encoding="utf-8").splitlines()
        # qid 依字串升冪（"12" < "7"）；同分 docid 字串升冪（"100" < "21"）；空結果不寫出
        self.assertEqual(lines, [
            f"12 Q0 5 1 0.100000 {NAME}",
            f"7 Q0 3 1 2.500000 {NAME}",
            f"7 Q0 100 2 1.000000 {NAME}",
            f"7 Q0 21 3 1.000000 {NAME}",
        ])
        self.assertEqual(runs.validate_run(path), [])
        self.assertEqual(runs.read_run(path), {"12": [("5", 0.1)], "7": [("3", 2.5), ("100", 1.0), ("21", 1.0)]})

    def test_depth_truncation(self) -> None:
        results = {"1": [(str(i), float(i)) for i in range(1, 21)]}
        path = runs.write_run(runs.run_path(self.dir, NAME), results, NAME, depth=5)
        got = runs.read_run(path, depth=5)["1"]
        self.assertEqual([d for d, _ in got], ["20", "19", "18", "17", "16"])

    def test_engine_results_round_trip(self) -> None:
        engine = reference_engine()
        results = {q["qid"]: engine.search_text(q["query"], "bm25") for q in load_queries()}
        path = runs.write_run(runs.run_path(self.dir, NAME), results, NAME, depth=1000)
        back = runs.read_run(path)
        for qid, ranked in results.items():
            self.assertEqual([d for d, _ in back[qid]], [d for d, _ in ranked])
            for (_, s1), (_, s2) in zip(back[qid], ranked):
                self.assertAlmostEqual(s1, s2, delta=10 ** -api.SCORE_DECIMALS)

    def test_write_rejects_bad_input(self) -> None:
        p = runs.run_path(self.dir, NAME)
        with self.assertRaises(runs.RunFormatError):
            runs.write_run(p, {"1": [("a", 1.0)]}, "bad name", depth=10)
        with self.assertRaises(runs.RunFormatError):
            runs.write_run(p, {"1": [("a", 1.0), ("a", 0.5)]}, NAME, depth=10)
        with self.assertRaises(runs.RunFormatError):
            runs.write_run(p, {"1": [("a b", 1.0)]}, NAME, depth=10)
        with self.assertRaises(runs.RunFormatError):
            runs.write_run(p, {"q 1": [("a", 1.0)]}, NAME, depth=10)
        with self.assertRaises(ValueError):
            runs.write_run(p, {"1": [("a", 1.0)]}, NAME, depth=0)

    def test_validate_detects_errors(self) -> None:
        ok = [f"1 Q0 a 1 2.000000 {NAME}", f"1 Q0 b 2 1.000000 {NAME}"]
        self.assertEqual(runs.validate_run_lines(ok, run_name=NAME), [])
        cases = {
            "欄": [f"1 Q0 a 1 2.0 {NAME} extra"],
            "Q0": [f"1 X a 1 2.0 {NAME}"],
            "rank 應為": [f"1 Q0 a 2 2.0 {NAME}"],
            "整數": [f"1 Q0 a one 2.0 {NAME}"],
            "數字": [f"1 Q0 a 1 high {NAME}"],
            "重複": [f"1 Q0 a 1 2.0 {NAME}", f"1 Q0 a 2 1.0 {NAME}"],
            "降冪": [f"1 Q0 a 1 1.0 {NAME}", f"1 Q0 b 2 2.0 {NAME}"],
            "同分 docid 升冪": [f"1 Q0 b 1 1.0 {NAME}", f"1 Q0 a 2 1.0 {NAME}"],
            "不連續": [f"1 Q0 a 1 1.0 {NAME}", f"2 Q0 a 1 1.0 {NAME}", f"1 Q0 b 2 0.5 {NAME}"],
            "字串升冪": [f"2 Q0 a 1 1.0 {NAME}", f"1 Q0 a 1 1.0 {NAME}"],
            "tag": [f"1 Q0 a 1 2.0 {NAME}", "1 Q0 b 2 1.0 other"],
            "空行": [""],
        }
        for needle, lines in cases.items():
            with self.subTest(case=needle):
                errors = runs.validate_run_lines(lines, run_name=NAME)
                self.assertTrue(any(needle in e for e in errors), errors)
        self.assertTrue(any("深度" in e for e in runs.validate_run_lines(ok, depth=1)))

    def test_read_rejects_invalid(self) -> None:
        p = runs.run_path(self.dir, NAME)
        p.write_text(f"1 Q0 a 2 1.0 {NAME}\n", encoding="utf-8")
        with self.assertRaises(runs.RunFormatError):
            runs.read_run(p)
        bad_name = self.dir / "whatever.trec"
        bad_name.write_text("1 Q0 a 1 1.0 whatever\n", encoding="utf-8")
        self.assertTrue(runs.validate_run(bad_name))

    def test_run_name_rule(self) -> None:
        for good in ("wands__bm25__none__base", "wands__bm25f_a__none__w32211", "wands__bm25__llm_v1__lam05"):
            runs.check_run_name(good)
        for bad in ("wands__bm26__none__base", "wands__bm25__none", "wands bm25", "wands__bm25__none__ba se"):
            with self.subTest(bad=bad), self.assertRaises(runs.RunFormatError):
                runs.check_run_name(bad)


class MetaTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _meta(self, **kw):
        cfg = test_config()
        inp = self.dir / "corpus.jsonl"
        inp.write_text("x\n", encoding="utf-8")
        args = dict(run_name=NAME, config=cfg.data, seed=cfg.get("output", "seed"), analyzer_ver="v1",
                    inputs=[inp], root=self.dir, extra={"model": "bm25"},
                    now=datetime(2026, 12, 11, tzinfo=timezone.utc), git=GIT)
        args.update(kw)
        return runs.build_meta(**args)

    def test_meta_fields(self) -> None:
        meta = self._meta()
        self.assertEqual(set(meta), set(runs.META_KEYS))
        self.assertEqual(meta["seed"], 42)
        self.assertEqual(meta["analyzer_ver"], "v1")
        self.assertEqual(meta["created_at"], "2026-12-11T00:00:00+00:00")
        # 路徑以 root 的相對路徑表示；值為 sha256
        self.assertEqual(meta["inputs"], {"corpus.jsonl": hashlib.sha256(b"x\n").hexdigest()})
        self.assertEqual(meta["config"]["rank"]["k1"], 1.2)
        self.assertEqual(runs.validate_meta(meta), [])

    def test_input_hash_changes_with_content(self) -> None:
        h1 = self._meta()["inputs"]["corpus.jsonl"]
        (self.dir / "corpus.jsonl").write_text("y\n", encoding="utf-8")
        inp = self.dir / "corpus.jsonl"
        h2 = runs.build_meta(NAME, {}, 1, "v1", [inp], root=self.dir, git=GIT)["inputs"]["corpus.jsonl"]
        self.assertNotEqual(h1, h2)

    def test_write_read_meta(self) -> None:
        run_file = runs.run_path(self.dir, NAME)
        path = runs.write_meta(run_file, self._meta())
        self.assertEqual(path.name, f"{NAME}.meta.json")
        self.assertEqual(runs.read_meta(run_file), self._meta())

    def test_invalid_meta_rejected(self) -> None:
        meta = self._meta()
        del meta["seed"]
        with self.assertRaises(runs.RunFormatError):
            runs.write_meta(runs.run_path(self.dir, NAME), meta)
        meta = self._meta(seed="42")
        self.assertTrue(runs.validate_meta(meta))

    def test_secrets_redacted(self) -> None:
        cfg = {"llm": {"api_key_env": "LLM_API_KEY", "api_key": "sk-secret", "token": "t"},
               "rank": {"k1": 1.2}, "list": [{"password": "p"}]}
        meta = self._meta(config=cfg)
        self.assertEqual(meta["config"]["llm"],
                         {"api_key_env": "LLM_API_KEY", "api_key": "<redacted>", "token": "<redacted>"})
        self.assertEqual(meta["config"]["list"], [{"password": "<redacted>"}])
        self.assertNotIn("sk-secret", json.dumps(meta))

    def test_git_info_shape(self) -> None:
        info = runs.git_info()
        self.assertEqual(set(info), {"commit", "dirty"})
        if info["commit"] is not None:
            self.assertRegex(info["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(runs.git_info(self.dir), {"commit": None, "dirty": None})


class FixtureRunTest(unittest.TestCase):
    """fixtures/runs/ 的假 run 與 meta 必須符合契約（成員 B 的評估工具以它們開發）。"""

    def test_fixture_runs_valid(self) -> None:
        files = sorted(fixture_path("runs").glob("*.trec"))
        self.assertGreaterEqual(len(files), 2)
        for f in files:
            with self.subTest(run=f.name):
                self.assertEqual(runs.validate_run(f, depth=test_config().get("output", "depth")), [])
                self.assertEqual(runs.read_meta(f)["run_name"], f.name[: -len(".trec")])


if __name__ == "__main__":
    unittest.main()
