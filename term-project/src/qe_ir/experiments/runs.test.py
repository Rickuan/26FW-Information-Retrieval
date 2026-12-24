"""`qe_ir/experiments/runs.py` 單元測試：TREC run 讀寫、格式驗證、§5 排序、meta（T00-04）。"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api

from qe_ir.experiments import runs
from qe_ir.core.testing import fixture_path, load_queries, reference_engine, test_config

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


class RegistryTest(unittest.TestCase):
    """T04-02：實驗登錄表（假 metrics.csv；真的 fixture metrics 見 rank_experiments.test.py）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.runs_dir = self.dir / "runs"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, name: str, *, meta: bool = True, ver: str = "v1", dirty: bool = False, extra=None) -> Path:
        path = runs.write_run(runs.run_path(self.runs_dir, name), {"q1": [("d1", 1.0)]}, name, depth=10)
        if meta:
            runs.write_meta(path, runs.build_meta(
                name, {"rank": {"k1": 1.2, "b": 0.75}}, 42, ver, [], git={"commit": "a" * 40, "dirty": dirty},
                now=datetime(2026, 12, 19, tzinfo=timezone.utc), extra=extra))
        return path

    def _metrics(self, rows) -> Path:
        path = self.dir / "metrics.csv"
        path.write_text("run_name,metric,value\n" + "".join(f"{r},{m},{v}\n" for r, m, v in rows), encoding="utf-8")
        return path

    def test_rows_metrics_and_warnings(self) -> None:
        ok = "w__bm25__none__base"
        weights = {"name": 3, "class": 2, "category": 2, "description": 1, "features": 1}
        self._run(ok)
        self._run("w__bm25f_a__none__w32211", ver="old", dirty=True,
                  extra={"model": "bm25f_a", "field_weights": weights})
        self._run("w__bm25__rocchio__lam05", meta=False)
        metrics = self._metrics([(ok, "ndcg@10", 0.7), (ok, "recall@100", 0.4), (ok, "map@1000", 0.5),
                                 (ok, "judged@10", 0.8)])
        stale = self._run("w__vsm__none__base")
        import os
        os.utime(metrics, (1_000_000, 1_000_000))  # metrics.csv 比 run 舊
        rows = {r["run_name"]: r for r in runs.registry_rows(self.runs_dir, metrics, "v1")}

        r = rows[ok]
        self.assertEqual((r["ndcg@10"], r["recall@100"], r["map"], r["judged@10"]), (0.7, 0.4, 0.5, 0.8))
        self.assertEqual((r["model"], r["qe"], r["variant"], r["git"]), ("bm25", "none", "base", "aaaaaaa"))
        self.assertEqual(r["params"], "k1=1.2 b=0.75")
        self.assertEqual(r["warnings"], ["指標過期（run 比 metrics.csv 新）"])

        f = rows["w__bm25f_a__none__w32211"]
        self.assertEqual(f["git"], "aaaaaaa+")
        self.assertIn("w=3/2/2/1/1", f["params"])  # api.FIELDS 順序
        self.assertEqual(f["warnings"], ["analyzer_ver 失效", "git dirty", "metrics.csv 無此 run"])
        self.assertIn("缺 meta", rows["w__bm25__rocchio__lam05"]["warnings"])
        self.assertIsNone(rows[stale.stem]["ndcg@10"])
        self.assertEqual(rows[stale.stem]["params"], "")  # vsm 不用 k1、b

    def test_missing_metrics_file(self) -> None:
        self._run("w__bm25__none__base")
        (row,) = runs.registry_rows(self.runs_dir, self.dir / "nope.csv", "v1")
        self.assertEqual(row["warnings"], ["metrics.csv 無此 run"])

    def test_lambda_param(self) -> None:
        self._run("w__bm25__rocchio__lam05", extra={"model": "bm25", "lambda": 0.5})
        (row,) = runs.registry_rows(self.runs_dir, None, "v1")
        self.assertEqual(row["params"], "k1=1.2 b=0.75 λ=0.5")

    def test_format(self) -> None:
        self._run("w__bm25__none__base")
        rows = runs.registry_rows(self.runs_dir, None, "v1")
        md = runs.format_registry(rows, current_analyzer_ver="v1", metrics_source="m.csv")
        self.assertEqual(md, runs.format_registry(rows, current_analyzer_ver="v1", metrics_source="m.csv"))
        self.assertNotIn("產生時間", md)  # 輸入沒變時重新產生不會有 diff
        self.assertIn("勿手改", md)
        self.assertIn("| `w__bm25__none__base` | bm25 | none | base |", md)
        self.assertIn("| — | — | — | — | metrics.csv 無此 run |", md)
        self.assertIn("共 1 個 run，1 個有警示。", md)
        self.assertIn("（沒有 run）", runs.format_registry([], current_analyzer_ver="v1",
                                                         metrics_source="m.csv"))


class GridTest(unittest.TestCase):
    """T04-03：`[[experiments]]` 網格（fixture corpus，記憶體內建索引）。"""

    EXPS = [
        {"run_name": "fixture__bm25__none__base", "model": "bm25", "qe": "none"},
        {"run_name": "fixture__bm25f_a__none__w02211", "model": "bm25f_a", "qe": "none", "field_weights": {"name": 0}},
        {"run_name": "fixture__bm25__none__k1x2", "model": "bm25", "qe": "none", "k1": 2.0},
        {"run_name": "fixture__bm25__rocchio__lam05", "model": "bm25", "qe": "rocchio", "lambda": 0.5},
    ]

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        self.corpus = fixture_path("processed", "corpus.jsonl")
        self.queries = fixture_path("processed", "queries.tsv")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _cfg(self, exps):
        from qe_ir.core.config import Config

        base = test_config()
        data = json.loads(json.dumps(base.data))
        data["experiments"] = exps
        return Config(data, base.root)

    def _grid(self, exps=None, **kw):
        return runs.run_grid(self._cfg(exps or self.EXPS), out_dir=self.out, queries_path=self.queries,
                             corpus=self.corpus, log=lambda *_: None, **kw)

    def test_runs_then_skips(self) -> None:
        first = self._grid()
        self.assertEqual(len(first["ran"]), 3)
        self.assertEqual(first["deferred"], ["fixture__bm25__rocchio__lam05"])
        mtimes = {p.name: p.stat().st_mtime_ns for p in self.out.glob("*.trec")}
        second = self._grid()
        self.assertEqual((second["ran"], len(second["skipped"])), ([], 3))
        self.assertEqual(mtimes, {p.name: p.stat().st_mtime_ns for p in self.out.glob("*.trec")})  # 沒有重寫

    def test_explicit_experiments_ignore_config_grid(self) -> None:
        """`experiments` 參數取代 config 的 `[[experiments]]`（T04-08 敏感度掃描用）。"""
        exps = [{"run_name": "fixture__bm25f_a__none__w32211-k2", "model": "bm25f_a", "qe": "none", "k1": 2.0}]
        done = runs.run_grid(self._cfg(self.EXPS), out_dir=self.out, queries_path=self.queries, corpus=self.corpus,
                             log=lambda *_: None, experiments=exps)
        self.assertEqual(done, {"ran": ["fixture__bm25f_a__none__w32211-k2"], "skipped": [], "deferred": []})
        self.assertEqual([p.name for p in self.out.glob("*.trec")], ["fixture__bm25f_a__none__w32211-k2.trec"])
        self.assertEqual(runs.read_meta(self.out / "fixture__bm25f_a__none__w32211-k2.trec")["extra"]["k1"], 2.0)

    def test_param_change_reruns_only_that_run(self) -> None:
        self._grid()
        exps = json.loads(json.dumps(self.EXPS))
        exps[2]["k1"] = 1.5
        done = self._grid(exps)
        self.assertEqual(done["ran"], ["fixture__bm25__none__k1x2"])
        self.assertEqual(runs.read_meta(self.out / "fixture__bm25__none__k1x2.trec")["extra"]["k1"], 1.5)

    def test_force_and_dry_run(self) -> None:
        dry = self._grid(dry_run=True)
        self.assertEqual(len(dry["ran"]), 3)
        self.assertEqual(list(self.out.glob("*.trec")), [])
        self._grid()
        self.assertEqual(len(self._grid(force=True)["ran"]), 3)
        self.assertEqual(self._grid(only=["fixture__bm25__none__base"], force=True)["ran"],
                         ["fixture__bm25__none__base"])

    def test_overrides_are_applied(self) -> None:
        from qe_ir.core.config import Config

        self._grid()
        meta = runs.read_meta(self.out / "fixture__bm25f_a__none__w02211.trec")
        self.assertEqual(meta["extra"]["field_weights"]["name"], 0.0)
        self.assertEqual(meta["extra"]["field_weights"]["class"], 2.0)  # 未列出的欄位沿用 config
        self.assertEqual(meta["extra"]["grid"], {"field_weights": {"name": 0}})
        # 與直接以覆寫後的設定開引擎、search_text 的結果相同
        ecfg = runs.experiment_config(test_config(), self.EXPS[1])
        engine = api.open_engine("index", corpus_path=self.corpus, cfg=ecfg)
        got = runs.read_run(self.out / "fixture__bm25f_a__none__w02211.trec")
        for q in load_queries():
            want = runs.read_run(runs.write_run(self.out / "x" / "fixture__bm25f_a__none__chk.trec",
                                                {q["qid"]: engine.search_text(q["query"], "bm25f_a")},
                                                "fixture__bm25f_a__none__chk", 1000)).get(q["qid"], [])
            self.assertEqual(got.get(q["qid"], []), want)
        self.assertIsInstance(ecfg, Config)

    def test_stemming_override_uses_its_own_analyzer(self) -> None:
        exps = [{"run_name": "fixture__bm25__none__nostem", "model": "bm25", "qe": "none", "stemming": False}]
        self._grid(exps)
        meta = runs.read_meta(self.out / "fixture__bm25__none__nostem.trec")
        self.assertNotEqual(meta["analyzer_ver"], api.analyzer_ver())
        self.assertFalse(meta["config"]["analyze"]["stemming"])
        self.assertEqual(self._grid(exps)["skipped"], ["fixture__bm25__none__nostem"])

    def test_invalid_experiments(self) -> None:
        bad = [
            [{"run_name": "fixture__bm25__none__x", "model": "vsm", "qe": "none"}],          # model 與名稱不符
            [{"run_name": "fixture__bm25__none__x", "model": "bm25", "qe": "none", "k3": 1}],  # 未知的鍵
            [{"run_name": "fixture__bm25f_a__none__x", "model": "bm25f_a", "field_weights": {"title": 1}}],
            [self.EXPS[0], self.EXPS[0]],                                                    # 重複
        ]
        for exps in bad:
            with self.subTest(exps=exps), self.assertRaises(ValueError):
                self._grid(exps)
        with self.assertRaises(ValueError):
            self._grid(only=["nope__bm25__none__x"])


if __name__ == "__main__":
    unittest.main()
