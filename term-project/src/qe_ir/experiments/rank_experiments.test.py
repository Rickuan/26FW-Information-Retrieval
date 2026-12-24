"""`qe_ir/experiments/rank_experiments.py` 測試（T04-01）：只用 fixture。"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import api
from qe_ir.evaluation import evaluate as ev
from qe_ir.experiments import rank_experiments as rx
from qe_ir.experiments import runs as runs_mod
from qe_ir.core.testing import test_config

BASE = "fixture__bm25__none__base"


def _with(cfg, **sections):
    """回傳覆寫了部分區段鍵值的 Config 複本（不修改 cfg）。"""
    import copy

    from qe_ir.core.config import Config

    data = copy.deepcopy(cfg.data)
    for sec, kv in sections.items():
        data.setdefault(sec, {}).update(kv)
    return Config(data, cfg.root)


class ModelTableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = test_config()
        cls.settings = ev.eval_settings(cls.cfg)
        cls.results, cls.qrels, _ = rx.fixture_runs(cls.cfg)
        cls.rows = rx.model_table(cls.results, cls.qrels, BASE, cls.settings, seed=42)

    def test_runs_and_metrics(self) -> None:
        self.assertEqual(rx.sort_runs(self.results),
                         [BASE, "fixture__vsm__none__base", "fixture__bm25f_a__none__w32211",
                          "fixture__bm25f_b__none__w32211"])
        metrics = rx.metric_names(int(self.settings["map_depth"]))
        self.assertEqual(len(self.rows), 4 * len(metrics))
        self.assertEqual([r["metric"] for r in self.rows[:len(metrics)]], metrics)
        self.assertEqual(self.rows[0]["run_name"], BASE)

    def test_baseline_row_is_empty(self) -> None:
        for r in self.rows:
            if r["run_name"] == BASE:
                self.assertEqual((r["delta"], r["raw_p"], r["adj_p"], r["is_sig"]), (None, None, None, None))

    def test_values_and_deltas_match_evaluate(self) -> None:
        kw = {"binary_threshold": int(self.settings["binary_threshold"]),
              "map_depth": int(self.settings["map_depth"])}
        means = {n: ev.evaluate_run(res, self.qrels, **kw)[0] for n, res in self.results.items()}
        for r in self.rows:
            if r["metric"] == rx.CONDENSED:
                continue
            self.assertAlmostEqual(r["value"], means[r["run_name"]][r["metric"]])
            if r["run_name"] != BASE:
                self.assertAlmostEqual(r["delta"], r["value"] - means[BASE][r["metric"]])

    def test_significance_matches_b_per_metric(self) -> None:
        kw = {"binary_threshold": int(self.settings["binary_threshold"]),
              "map_depth": int(self.settings["map_depth"])}
        per_q = {n: ev.evaluate_run(res, self.qrels, **kw)[1] for n, res in self.results.items()}
        map_metric = f"map@{self.settings['map_depth']}"
        for metric in ("ndcg@10", "recall@100", map_metric):
            expected = ev.significance_test(
                per_q[BASE][metric], {n: per_q[n][metric] for n in self.results if n != BASE},
                method=self.settings["sig_test"], mtc_method=self.settings["mtc_method"],
                alpha=self.settings["alpha"], seed=42)
            got = {r["run_name"]: r for r in self.rows if r["metric"] == metric and r["run_name"] != BASE}
            for e in expected:
                self.assertEqual(got[e["run_name"]]["adj_p"], e["adj_p"])
                self.assertEqual(got[e["run_name"]]["is_sig"], e["is_sig"])

    def test_untested_metrics_have_no_p(self) -> None:
        for r in self.rows:
            if r["metric"] in ("judged@10", rx.CONDENSED) and r["run_name"] != BASE:
                self.assertIsNotNone(r["delta"])
                self.assertIsNone(r["adj_p"])

    def test_missing_baseline(self) -> None:
        with self.assertRaises(ValueError):
            rx.model_table(self.results, self.qrels, "fixture__bm25__none__nope", self.settings, seed=42)

    def test_csv_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = rx.write_table_csv(Path(tmp) / "t" / "rank_models.csv", self.rows)
            with path.open(encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
        self.assertEqual(tuple(rows[0]), rx.CSV_FIELDS)
        self.assertEqual(len(rows), len(self.rows) + 1)
        self.assertEqual(rows[1][3:], ["", "", "", ""])  # baseline 列
        tested = [r for r in rows[1:] if r[0] != BASE and r[1] == "ndcg@10"]
        self.assertTrue(all(r[6] in ("true", "false") for r in tested))

    def test_markdown(self) -> None:
        md = rx.format_markdown(self.rows, baseline=BASE, settings=self.settings, n_queries=len(self.qrels),
                                notes=["附註"], provisional=True)
        self.assertIn("**暫定**", md)
        self.assertIn("bm25（baseline）", md)
        self.assertIn("condensed nDCG@10", md)
        self.assertIn("- 附註", md)
        self.assertIn("偏向未標註文件較多的系統", md)  # condensed-list 的偏差須註明，不下歸因結論
        self.assertNotIn("**暫定**", rx.format_markdown(
            self.rows, baseline=BASE, settings=self.settings, n_queries=len(self.qrels)))


class AblationTest(unittest.TestCase):
    """T04-05：欄位消融（fixture，記憶體內）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = test_config()
        cls.settings = ev.eval_settings(cls.cfg)
        cls.results, cls.full, cls.exps, cls.qrels = rx.fixture_ablation(cls.cfg)
        cls.rows = rx.ablation_table(cls.results, cls.full, cls.qrels, cls.settings, seed=42)

    def test_experiment_list(self) -> None:
        exps = rx.ablation_experiments(self.cfg, dataset="wands")
        self.assertEqual(len(exps), 10)
        self.assertEqual([e["run_name"].split("__")[3] for e in exps[:5]],
                         ["w02211", "w30211", "w32011", "w32201", "w32210"])  # api.FIELDS 順序
        self.assertEqual([rx.removed_field(e) for e in exps[:5]], list(api.FIELDS))
        self.assertEqual({e["model"] for e in exps}, set(rx.ABLATION_MODELS))

    def test_config_grid_has_every_ablation(self) -> None:
        """config.toml 的 [[experiments]] 必須包含消融清單（run --grid 才會產生它們）。"""
        grid = {e["run_name"]: e for e in self.cfg.data.get("experiments", [])}
        for e in rx.ablation_experiments(self.cfg):
            with self.subTest(run=e["run_name"]):
                self.assertIn(e["run_name"], grid)
                self.assertEqual({k: grid[e["run_name"]].get(k) for k in e}, e)

    def test_rows_and_baselines(self) -> None:
        n_metrics = len(rx.metric_names(int(self.settings["map_depth"])))
        self.assertEqual(len(self.rows), 2 * 6 * n_metrics)
        for r in self.rows:
            if r["run_name"] in self.full.values():
                self.assertIsNone(r["delta"])
            else:
                self.assertIsNotNone(r["delta"])

    def test_significance_family_is_per_model(self) -> None:
        kw = {"binary_threshold": int(self.settings["binary_threshold"]),
              "map_depth": int(self.settings["map_depth"])}
        model = "bm25f_a"
        per_q = {n: ev.evaluate_run(res, self.qrels, **kw)[1] for n, res in self.results[model].items()}
        base = self.full[model]
        expected = ev.significance_test(
            per_q[base]["ndcg@10"], {n: per_q[n]["ndcg@10"] for n in per_q if n != base},
            method=self.settings["sig_test"], mtc_method=self.settings["mtc_method"],
            alpha=self.settings["alpha"], seed=42)
        got = {r["run_name"]: r for r in self.rows if r["metric"] == "ndcg@10"}
        self.assertEqual(len(expected), 5)
        for e in expected:
            self.assertEqual(got[e["run_name"]]["adj_p"], e["adj_p"])

    def test_markdown(self) -> None:
        weights = {f: self.cfg.get("rank", "field_weights")[f] for f in api.FIELDS}
        kw = dict(exps=self.exps, full_runs=self.full, settings=self.settings, n_queries=len(self.qrels),
                  base_weights=weights)
        md = rx.format_ablation(self.rows, **kw)
        self.assertIn("# 欄位消融（敏感度分析）", md)
        self.assertIn("## bm25f_a", md)
        self.assertIn("## bm25f_b", md)
        self.assertIn("移除任一欄位都沒有使 nDCG@10 下降", md)  # fixture 上 nDCG@10 全為 1
        rows = [dict(r) for r in self.rows]
        for r in rows:
            if r["run_name"] == "fixture__bm25f_a__none__w30211" and r["metric"] == "ndcg@10":
                r["delta"] = -0.2
        self.assertIn("移除 `class` 時 nDCG@10 下降最多（-0.2000）", rx.format_ablation(rows, **kw))

    def test_fixture_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(action="ablation", fixture=True, out_dir=Path(tmp))
            with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            self.assertTrue((Path(tmp) / "rank_ablation.csv").is_file())
            self.assertTrue((Path(tmp) / "rank_ablation.md").is_file())


class K1SweepTest(unittest.TestCase):
    """T04-08：bm25f_a 的 k1 一維掃描（fixture；網格執行器寫到暫存目錄）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = test_config()
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name)
        args = argparse.Namespace(action="k1-sweep", fixture=True, force=False, out_dir=cls.out)
        with mock.patch("qe_ir.core.config.load_config", return_value=cls.cfg), \
                contextlib.redirect_stdout(io.StringIO()):
            cls.rc = rx.run(args)
        with (cls.out / "k1_sweep.csv").open(encoding="utf-8") as fh:
            cls.rows = list(csv.DictReader(fh))
        cls.md = (cls.out / "k1_sweep.md").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_settings_and_experiments(self) -> None:
        model, ref, k1s = rx.k1_sweep_settings(self.cfg)
        self.assertEqual((model, ref), ("bm25f_a", "bm25f_b"))
        self.assertEqual(k1s, sorted(k1s))
        self.assertIn(float(self.cfg.get("rank", "k1")), k1s)  # 主表值作錨點
        exps = rx.k1_sweep_experiments(self.cfg, "wands")
        self.assertEqual(exps[0], {"run_name": f"wands__bm25f_a__none__w32211-k{k1s[0]:g}", "model": "bm25f_a",
                                   "qe": "none", "k1": k1s[0]})
        for e in exps:
            runs_mod.check_run_name(e["run_name"])

    def test_sweep_runs_are_never_scanned(self) -> None:
        """掃描 run 不在 [[experiments]]、不在主表清單，sensitivity_dir 也不在 runs_dir 底下（B 的 eval 只掃 runs_dir）。"""
        names = {e["run_name"] for e in rx.k1_sweep_experiments(self.cfg, "wands")}
        self.assertFalse(names & {e["run_name"] for e in self.cfg.data["experiments"]})
        self.assertFalse(names & set(rx.model_runs(self.cfg)))
        sens, runs_dir = self.cfg.path("rank_report", "sensitivity_dir"), self.cfg.path("paths", "runs_dir")
        self.assertFalse(sens.resolve().is_relative_to(runs_dir.resolve()))

    def test_invalid_settings(self) -> None:
        for kv in ({"k1_sweep_model": "vsm"}, {"k1_sweep_reference": "bm25f_a"}, {"k1_sweep": []},
                   {"k1_sweep": [1.0, 1.0]}, {"k1_sweep": [0.0, 1.2]}):
            with self.subTest(kv=kv), self.assertRaises(ValueError):
                rx.k1_sweep_settings(_with(self.cfg, rank_report=kv))

    def test_fixture_command_outputs(self) -> None:
        self.assertEqual(self.rc, 0)
        k1s = rx.k1_sweep_settings(self.cfg)[2]
        self.assertEqual([float(r["k1"]) for r in self.rows], k1s)
        self.assertEqual(len(list((self.out / "runs").glob("*.trec"))), len(k1s))
        self.assertEqual(list(self.rows[0])[:2], ["k1", "run_name"])
        self.assertIn("敏感度分析，不改變主表", self.md)
        self.assertIn("最佳 k1 是用全部", self.md)
        self.assertIn("p 值為單一比較、未做多重比較校正", self.md)
        self.assertIn("與主表 `fixture__bm25f_a__none__w32211` 指標一致", self.md)  # 錨點

    def test_anchor_run_equals_main_engine(self) -> None:
        """k1 = 主表值的掃描 run 與 fixture_runs 的 bm25f_a 結果相同（網格只改 k1）。"""
        results, _, _ = rx.fixture_runs(self.cfg)
        k1 = float(self.cfg.get("rank", "k1"))
        name = f"fixture__bm25f_a__none__w32211-k{k1:g}"
        got = runs_mod.read_run(runs_mod.run_path(self.out / "runs", name), depth=1000)
        want = results["fixture__bm25f_a__none__w32211"]
        self.assertEqual({q: [d for d, _ in r] for q, r in got.items()},
                         {q: [d for d, _ in r] for q, r in want.items() if r})

    def test_metrics_and_best_k1_use_b_tools(self) -> None:
        settings = ev.eval_settings(self.cfg)
        means = {1.0: {"ndcg@10": 0.5, "recall@100": 0.2, "map@1000": 0.3},
                 2.0: {"ndcg@10": 0.7, "recall@100": 0.2, "map@1000": 0.1}}
        pq = {k: {m: {"q1": v, "q2": v} for m, v in d.items()} for k, d in means.items()}
        ref = {"ndcg@10": 0.6, "recall@100": 0.1, "map@1000": 0.2}
        ref_pq = {m: {"q1": v, "q2": v} for m, v in ref.items()}
        tests = rx.best_k1_tests(means, pq, ref, ref_pq, settings, seed=42)
        self.assertEqual([(t["metric"], t["k1"]) for t in tests],
                         [("ndcg@10", 2.0), ("recall@100", 1.0), ("map@1000", 1.0)])  # 同分取較小 k1
        self.assertAlmostEqual(tests[0]["delta"], 0.1)

    def test_fixture_requires_out_dir(self) -> None:
        args = argparse.Namespace(action="k1-sweep", fixture=True, force=False, out_dir=None)
        with mock.patch("qe_ir.core.config.load_config", return_value=self.cfg), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rx.run(args), 2)

    def test_rerun_skips_existing_runs(self) -> None:
        mtimes = {p.name: p.stat().st_mtime_ns for p in (self.out / "runs").glob("*.trec")}
        args = argparse.Namespace(action="k1-sweep", fixture=True, force=False, out_dir=self.out)
        with mock.patch("qe_ir.core.config.load_config", return_value=self.cfg), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rx.run(args), 0)
        self.assertEqual(mtimes, {p.name: p.stat().st_mtime_ns for p in (self.out / "runs").glob("*.trec")})


class EfficiencyTest(unittest.TestCase):
    """T04-04：fixture 上可跑；efficiency.csv 符合 CONTRACTS §2（item,value,unit）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = test_config()
        fx = cls.cfg.path("paths", "fixtures_dir") / "processed"
        cls.rows = rx.measure_efficiency(cls.cfg, fx / "corpus.jsonl", fx / "queries.tsv", repeats=2)
        cls.v = {item: (value, unit) for item, value, unit in cls.rows}

    def test_items(self) -> None:
        self.assertEqual(self.v["num_docs"], (10.0, "count"))
        self.assertEqual(self.v["queries"], (4.0, "count"))
        self.assertEqual(self.v["latency_repeats"], (2.0, "count"))
        for item in ("index_size", "index_build_time", "index_load_time", "build_peak_rss"):
            self.assertGreater(self.v[item][0], 0, item)
        for m in api.MODELS:
            p50, p95 = self.v[f"query_latency_p50_{m}"], self.v[f"query_latency_p95_{m}"]
            self.assertEqual((p50[1], p95[1]), ("ms", "ms"))
            self.assertGreater(p50[0], 0)
            self.assertGreaterEqual(p95[0], p50[0])

    def test_csv_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = rx.write_efficiency_csv(Path(tmp) / "efficiency.csv", self.rows)
            with path.open(encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
        self.assertEqual(rows[0], ["item", "value", "unit"])
        self.assertEqual(len(rows), len(self.rows) + 1)
        self.assertTrue(all(float(r[1]) >= 0 for r in rows[1:]))  # 只放數值
        info = rx.machine_info()
        self.assertLessEqual({"cpu", "cpu_logical_cores", "ram_total_gib", "python", "os", "numpy"}, set(info))
        md = rx.format_efficiency(self.rows, info, dataset="fixture")
        self.assertIn(info["python"], md)
        for m in api.MODELS:
            self.assertIn(f"| {m} |", md)

    def test_invalid(self) -> None:
        fx = self.cfg.path("paths", "fixtures_dir") / "processed"
        with self.assertRaises(ValueError):
            rx.measure_efficiency(self.cfg, fx / "corpus.jsonl", fx / "queries.tsv", repeats=0)
        args = argparse.Namespace(action="efficiency", fixture=True, repeats=1, out_dir=None)
        with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rx.run(args), 2)

    def test_fixture_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(action="efficiency", fixture=True, repeats=1, out_dir=Path(tmp))
            with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            self.assertTrue((Path(tmp) / "efficiency.csv").is_file())
            self.assertTrue((Path(tmp) / "tables" / "efficiency.md").is_file())


QE_NAMES = ["wands__bm25__rocchio__lam06", "wands__bm25__rm3__lam05", "wands__bm25__llm_v1__lam05"]


def _write_results_runs(cfg, runs_dir: Path, *, lam_override: dict | None = None, ver: str = "a2-test",
                        llm_snapshot: dict | None = None) -> None:
    """把 fixture 的 7 份結果以 wands 名稱寫進 runs_dir，附 meta（QE 的 extra 依 [qe] λ，可覆寫）。"""
    results, _, _ = rx.fixture_runs(cfg)
    qe_res = rx.fixture_qe_runs(cfg)
    by_name = {n.replace("fixture__", "wands__", 1): r for n, r in {**results, **qe_res}.items()}
    for name in [*rx.model_runs(cfg), *QE_NAMES]:
        path = runs_mod.write_run(runs_mod.run_path(runs_dir, name), by_name[name], name, 1000)
        extra = {"model": name.split("__")[1]}
        snap = dict(cfg.data)
        if name in QE_NAMES:
            method = rx.qe_method(name)
            extra.update(qe=method, **{"lambda": (lam_override or {}).get(method, rx.qe_lambda(cfg, method))})
            if method == "llm" and llm_snapshot is not None:
                snap = {**snap, "llm": {**snap.get("llm", {}), **llm_snapshot}}
        meta = runs_mod.build_meta(name, snap, 42, ver, inputs=[], root=cfg.root, extra=extra,
                                   git={"commit": "0" * 40, "dirty": False})
        runs_mod.write_meta(path, meta)


class ResultsTest(unittest.TestCase):
    """T08-03 結果總表（D-41）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = test_config()
        cls.settings = ev.eval_settings(cls.cfg)
        cls.results, cls.qrels, _ = rx.fixture_runs(cls.cfg)
        cls.models = [r for r in rx.sort_runs(cls.results) if r != BASE]
        cls.qe = list(rx.fixture_qe_runs(cls.cfg))
        cls.all = {**cls.results, **rx.fixture_qe_runs(cls.cfg)}
        cls.families = {"model": cls.models, "qe": cls.qe}
        cls.rows = rx.model_table(cls.all, cls.qrels, BASE, cls.settings, 42, families=cls.families)

    def test_qe_runs_from_config(self) -> None:
        self.assertEqual(rx.qe_runs(self.cfg), QE_NAMES)
        self.assertEqual(self.qe, ["fixture__" + n.split("__", 1)[1] for n in QE_NAMES])
        self.assertEqual([rx.qe_lambda(self.cfg, m) for m in ("rocchio", "rm3", "llm")], [0.6, 0.5, 0.5])

    def test_qe_runs_invalid(self) -> None:
        bad = [QE_NAMES[:2], [*QE_NAMES, "wands__bm25__rm3__lam07"], [QE_NAMES[0], QE_NAMES[0], QE_NAMES[2]],
               [QE_NAMES[0].replace("__bm25__", "__bm25f_a__"), *QE_NAMES[1:]],
               ["wands__bm25__none__base", *QE_NAMES[1:]], ["bad", *QE_NAMES[1:]]]
        for names in bad:
            with self.subTest(names=names), self.assertRaises(ValueError):
                rx.qe_runs(_with(test_config(), rank_report={"qe_runs": names}))

    def test_two_families_each_m3(self) -> None:
        real = ev.significance_test
        with mock.patch.object(rx.ev, "significance_test", side_effect=real) as spy:
            rx.model_table(self.all, self.qrels, BASE, self.settings, 42, families=self.families)
        self.assertEqual(spy.call_count, 6)  # 3 個指標 × 2 個 family
        self.assertEqual(sorted(sorted(c.args[1]) for c in spy.call_args_list),
                         sorted([sorted(self.models)] * 3 + [sorted(self.qe)] * 3))

    def test_model_rows_equal_models_table(self) -> None:
        """排序模型 family 與 baseline 的列和 `rank-report models` 完全相同（D-41：報告數字不互相矛盾）。"""
        ref = rx.model_table(self.results, self.qrels, BASE, self.settings, 42)
        got = [r for r in self.rows if r["family"] in ("baseline", "model")]
        self.assertEqual([{k: v for k, v in r.items() if k != "family"} for r in got],
                         [{k: v for k, v in r.items() if k != "family"} for r in ref])

    def test_row_order_and_family(self) -> None:
        names = list(dict.fromkeys(r["run_name"] for r in self.rows))
        self.assertEqual(names, [BASE, *self.models, *self.qe])
        fam = {r["run_name"]: r["family"] for r in self.rows}
        self.assertEqual(fam[BASE], "baseline")
        self.assertEqual({fam[n] for n in self.qe}, {"qe"})

    def test_families_must_partition(self) -> None:
        bad = [{"model": self.models, "qe": self.qe[:2]}, {"model": self.models, "qe": [*self.qe, self.models[0]]},
               {"model": [BASE, *self.models], "qe": self.qe}]
        for fam in bad:
            with self.subTest(fam=fam), self.assertRaises(ValueError):
                rx.model_table(self.all, self.qrels, BASE, self.settings, 42, families=fam)

    def test_csv_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = rx.write_table_csv(Path(tmp) / "results.csv", self.rows, rx.RESULTS_FIELDS)
            with path.open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
        self.assertEqual(list(rows[0]), list(rx.RESULTS_FIELDS))
        self.assertEqual({r["family"] for r in rows}, {"baseline", "model", "qe"})
        md = rx.format_results(self.rows, baseline=BASE, settings=self.settings, n_queries=len(self.qrels),
                               lambdas={"rocchio": 0.6, "rm3": 0.5, "llm": 0.5})
        for text in ("**排序模型**", "**QE（bm25 + λ）**", "rocchio（λ = 0.6）", "condensed nDCG@10", "m = 3、3"):
            self.assertIn(text, md)
        self.assertLess(md.index("**排序模型**"), md.index("**QE（bm25 + λ）**"))

    def test_meta_checks(self) -> None:
        cases = [({}, None, None), ({"lam_override": {"rm3": 0.7}}, None, "λ"),
                 ({"llm_snapshot": {"model": "other-model"}}, None, "model")]
        for kw, _, err in cases:
            with self.subTest(kw=kw), tempfile.TemporaryDirectory() as tmp:
                _write_results_runs(self.cfg, Path(tmp), **kw)
                paths = [runs_mod.run_path(Path(tmp), n) for n in [*rx.model_runs(self.cfg), *QE_NAMES]]
                if err is None:
                    self.assertEqual(rx.check_results_meta(self.cfg, paths, QE_NAMES), "a2-test")
                else:
                    with self.assertRaisesRegex(ValueError, err):
                        rx.check_results_meta(self.cfg, paths, QE_NAMES)
        with tempfile.TemporaryDirectory() as tmp:  # analyzer_ver 不一致、缺 meta
            _write_results_runs(self.cfg, Path(tmp))
            paths = [runs_mod.run_path(Path(tmp), n) for n in [*rx.model_runs(self.cfg), *QE_NAMES]]
            meta = runs_mod.read_meta(paths[-1])
            runs_mod.write_meta(paths[-1], {**meta, "analyzer_ver": "a2-other"})
            with self.assertRaisesRegex(ValueError, "analyzer_ver"):
                rx.check_results_meta(self.cfg, paths, QE_NAMES)
            runs_mod.meta_path(paths[0]).unlink()
            with self.assertRaisesRegex(ValueError, "meta"):
                rx.check_results_meta(self.cfg, paths, QE_NAMES)

    def test_command_writes_csv_and_report_without_git(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            _write_results_runs(self.cfg, tmp / "runs")
            report = tmp / "docs" / "results.md"
            cfg = _with(self.cfg, paths={"runs_dir": str(tmp / "runs"), "results_report": str(report)},
                        data={"processed_dir": "fixtures/processed"}, eval={"eval_dir": str(tmp / "eval")})
            args = argparse.Namespace(action="results", fixture=False, out_dir=None)
            with mock.patch("qe_ir.core.config.load_config", return_value=cfg), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            md = (tmp / "eval" / "tables" / "results.md").read_text(encoding="utf-8")
            self.assertEqual(report.read_text(encoding="utf-8"), md)
            with (tmp / "eval" / "tables" / "results.csv").open(encoding="utf-8") as fh:
                names = {r["run_name"] for r in csv.DictReader(fh)}
        self.assertEqual(names, {*rx.model_runs(self.cfg), *QE_NAMES})
        self.assertNotIn("0" * 7, md)  # 不寫 git hash（meta 中的 commit 為全 0）
        self.assertNotIn("git", md)
        self.assertIn("a2-test", md)

    def test_command_bad_lambda_and_fixture_out_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            _write_results_runs(self.cfg, tmp / "runs", lam_override={"llm": 0.3})
            cfg = _with(self.cfg, paths={"runs_dir": str(tmp / "runs"), "results_report": str(tmp / "r.md")},
                        data={"processed_dir": "fixtures/processed"}, eval={"eval_dir": str(tmp / "eval")})
            err = io.StringIO()
            with mock.patch("qe_ir.core.config.load_config", return_value=cfg), contextlib.redirect_stderr(err):
                self.assertEqual(rx.run(argparse.Namespace(action="results", fixture=False, out_dir=None)), 2)
            self.assertIn("lambda_llm", err.getvalue())
            self.assertFalse((tmp / "r.md").exists())
        with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rx.run(argparse.Namespace(action="results", fixture=True, out_dir=None)), 2)

    def test_fixture_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(action="results", fixture=True, out_dir=Path(tmp))
            with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["results.csv", "results.md"])


class InputTest(unittest.TestCase):
    def test_model_runs_ignores_experiment_grid(self) -> None:
        """主表 run 來自 `[rank_report] model_runs`：config 的 [[experiments]] 有消融項目時仍只有四個。"""
        cfg = test_config()
        self.assertTrue(any(e["run_name"].endswith("w02211") for e in cfg.data["experiments"]))  # 有消融項目
        names = rx.model_runs(cfg)
        self.assertEqual(names, ["wands__bm25__none__base", "wands__vsm__none__base",
                                 "wands__bm25f_a__none__w32211", "wands__bm25f_b__none__w32211"])

    def test_model_runs_invalid(self) -> None:
        good = ["wands__bm25__none__base", "wands__vsm__none__base",
                "wands__bm25f_a__none__w32211", "wands__bm25f_b__none__w32211"]
        bad = [good[:3], good + ["wands__bm25f_a__none__w02211"], [*good[:3], "wands__bm25f_a__none__w02211"],
               [good[0].replace("none", "rocchio"), *good[1:]], ["bad name", *good[1:]]]
        for names in bad:
            with self.subTest(names=names), self.assertRaises(ValueError):
                rx.model_runs(_with(test_config(), rank_report={"model_runs": names}))

    def test_load_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = runs_mod.write_run(Path(tmp) / f"{BASE}.trec", {"q1": [("d1", 1.0)]}, BASE, 10)
            results, notes = rx.load_runs([path], 10)
            self.assertEqual(results, {BASE: {"q1": [("d1", 1.0)]}})
            self.assertEqual(notes, [f"`{BASE}`：缺少 meta"])
            with self.assertRaises(FileNotFoundError):
                rx.load_runs([Path(tmp) / "missing.trec"], 10)

    def test_tie_probe_returns_bool(self) -> None:
        self.assertIsInstance(rx.b_ties_follow_contract(), bool)

    def test_tie_probe_detects_both_cases(self) -> None:
        """探測只依 B 的 evaluate_run 結果判斷：依契約排序 → True；未依契約 → False。"""
        with mock.patch.object(rx.ev, "evaluate_run", return_value=({"ndcg@10": 1.0}, {})) as m:
            self.assertTrue(rx.b_ties_follow_contract())
        (results, qrels), _ = m.call_args
        self.assertEqual({len(d) for d, _ in results["q"]} | {len(d) for d in qrels["q"]}, {2})  # fixture 寬度
        with mock.patch.object(rx.ev, "evaluate_run", return_value=({"ndcg@10": 0.0}, {})):
            self.assertFalse(rx.b_ties_follow_contract())


class CommandTest(unittest.TestCase):
    def test_fixture_command_writes_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(action="models", fixture=True, runs=None, baseline=None, out_dir=Path(tmp))
            with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            self.assertTrue((Path(tmp) / "rank_models.csv").is_file())
            self.assertIn("nDCG@10", (Path(tmp) / "rank_models.md").read_text(encoding="utf-8"))

    def test_registry_from_fixture_runs_and_b_metrics(self) -> None:
        """T04-02 DoD：以 B 的 `eval --fixture` 產生真的 fixture metrics.csv，再產生登錄表。"""
        with tempfile.TemporaryDirectory() as tmp:
            eval_args = argparse.Namespace(runs=None, qrels=None, baseline=None, out_dir=tmp, grade_map=None,
                                           sig_test=None, mtc=None, condensed=False, bootstrap=False, fixture=True)
            with mock.patch("qe_ir.core.config.get_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ev.run(eval_args), 0)
            out = Path(tmp) / "experiments.md"
            args = argparse.Namespace(action="registry", fixture=True, runs_dir=None,
                                      metrics=Path(tmp) / "metrics.csv", out=out)
            with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            md = out.read_text(encoding="utf-8")
            metrics = runs_mod.read_metrics_csv(Path(tmp) / "metrics.csv")
        self.assertIn("# 實驗登錄表", md)
        for name in ("fixture__bm25__none__base", "fixture__bm25__rocchio__lam05"):
            self.assertIn(f"`{name}`", md)
            self.assertIn(f"{metrics[name]['ndcg@10']:.4f}", md)
        self.assertNotIn("metrics.csv 無此 run", md)

    def test_models_default_runs_ignore_ablation(self) -> None:
        """不帶 --runs：runs_dir 與 [[experiments]] 都有消融 run 時，主表仍只有 4 個 run，Holm 每個 family 3 個比較。"""
        cfg0 = test_config()
        results, _, _ = rx.fixture_runs(cfg0)
        abl, _, exps, _ = rx.fixture_ablation(cfg0)
        by_model = {n.split("__")[1]: res for n, res in results.items()}
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = Path(tmp) / "runs"
            for name in rx.model_runs(cfg0):  # wands 名稱、fixture 內容
                runs_mod.write_run(runs_mod.run_path(runs_dir, name), by_model[name.split("__")[1]], name, 1000)
            for e in rx.ablation_experiments(cfg0):  # 消融 run 也在 runs_dir
                fx_name = e["run_name"].replace("wands__", "fixture__", 1)
                runs_mod.write_run(runs_mod.run_path(runs_dir, e["run_name"]), abl[e["model"]][fx_name],
                                   e["run_name"], 1000)
            cfg = _with(cfg0, paths={"runs_dir": str(runs_dir)}, data={"processed_dir": "fixtures/processed"})
            args = argparse.Namespace(action="models", fixture=False, runs=None, baseline=None, out_dir=Path(tmp))
            real_test = ev.significance_test
            with mock.patch("qe_ir.core.config.load_config", return_value=cfg), \
                    mock.patch.object(rx.ev, "significance_test", side_effect=real_test) as spy, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            with (Path(tmp) / "rank_models.csv").open(encoding="utf-8") as fh:
                names = {r["run_name"] for r in csv.DictReader(fh)}
        self.assertEqual(names, set(rx.model_runs(cfg0)))
        self.assertEqual(spy.call_count, 3)  # nDCG@10、Recall@100、MAP 各一個 family
        for call in spy.call_args_list:
            self.assertEqual(len(call.args[1]), 3)  # 每個 family m = 3

    def test_registry_fixture_requires_out(self) -> None:
        args = argparse.Namespace(action="registry", fixture=True, runs_dir=None, metrics=None, out=None)
        with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rx.run(args), 2)

    def test_bad_baseline_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(action="models", fixture=True, runs=None, baseline="x", out_dir=Path(tmp))
            with mock.patch("qe_ir.core.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rx.run(args), 2)



def _write_meta_run(cfg, runs_dir: Path, name: str, res) -> None:
    """以 wands 名稱寫一個 run 與 meta（commit 全 0，供檢查報告不含 git hash）。"""
    path = runs_mod.write_run(runs_mod.run_path(runs_dir, name), res, name, 1000)
    meta = runs_mod.build_meta(name, dict(cfg.data), 42, "a2-test", inputs=[], root=cfg.root,
                               extra={"model": name.split("__")[1]}, git={"commit": "0" * 40, "dirty": False})
    runs_mod.write_meta(path, meta)


class DocsReportTest(unittest.TestCase):
    """models／ablation／efficiency：未指定 --out-dir 時另寫 [paths] 的 docs 報告（比照 results）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = test_config()

    def _cfg(self, tmp: Path, **paths):
        return _with(self.cfg, paths={"runs_dir": str(tmp / "runs"), **paths},
                     data={"processed_dir": "fixtures/processed"}, eval={"eval_dir": str(tmp / "eval")})

    def _run(self, cfg, args) -> None:
        with mock.patch("qe_ir.core.config.load_config", return_value=cfg), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rx.run(args), 0)

    def test_models_writes_docs_report_without_git(self) -> None:
        results, _, _ = rx.fixture_runs(self.cfg)
        by_model = {n.split("__")[1]: r for n, r in results.items()}
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name in rx.model_runs(self.cfg):
                _write_meta_run(self.cfg, tmp / "runs", name, by_model[name.split("__")[1]])
            report = tmp / "docs" / "rank_models.md"
            cfg = self._cfg(tmp, models_report=str(report))
            self._run(cfg, argparse.Namespace(action="models", fixture=False, runs=None, baseline=None, out_dir=None))
            md = (tmp / "eval" / "tables" / "rank_models.md").read_text(encoding="utf-8")
            self.assertEqual(report.read_text(encoding="utf-8"), md)
            report.unlink()  # 指定 --out-dir 時只寫那裡
            self._run(cfg, argparse.Namespace(action="models", fixture=False, runs=None, baseline=None,
                                              out_dir=tmp / "other"))
            self.assertFalse(report.exists())
        self.assertNotIn("git", md)
        self.assertIn("a2-test", md)

    def test_ablation_writes_docs_report_without_git(self) -> None:
        full_res, _, _ = rx.fixture_runs(self.cfg)
        abl, _, _, _ = rx.fixture_ablation(self.cfg)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            weights = self.cfg.get("rank", "field_weights")
            for m in rx.ABLATION_MODELS:
                name = rx.full_run_name("wands", m, weights)
                _write_meta_run(self.cfg, tmp / "runs", name, full_res[name.replace("wands__", "fixture__", 1)])
            for e in rx.ablation_experiments(self.cfg):
                fx = e["run_name"].replace("wands__", "fixture__", 1)
                _write_meta_run(self.cfg, tmp / "runs", e["run_name"], abl[e["model"]][fx])
            report = tmp / "docs" / "rank_ablation.md"
            self._run(self._cfg(tmp, ablation_report=str(report)),
                      argparse.Namespace(action="ablation", fixture=False, out_dir=None))
            md = (tmp / "eval" / "tables" / "rank_ablation.md").read_text(encoding="utf-8")
            self.assertEqual(report.read_text(encoding="utf-8"), md)
        self.assertNotIn("git", md)
        self.assertIn("a2-test", md)

    def test_efficiency_writes_docs_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            report = tmp / "docs" / "efficiency.md"
            self._run(self._cfg(tmp, efficiency_report=str(report)),
                      argparse.Namespace(action="efficiency", fixture=False, repeats=1, out_dir=None))
            md = (tmp / "eval" / "tables" / "efficiency.md").read_text(encoding="utf-8")
            self.assertEqual(report.read_text(encoding="utf-8"), md)
            self.assertTrue((tmp / "eval" / "efficiency.csv").is_file())

    def test_fixture_with_out_dir_skips_docs_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cfg = self._cfg(tmp, models_report=str(tmp / "m.md"), ablation_report=str(tmp / "a.md"),
                            efficiency_report=str(tmp / "e.md"))
            self._run(cfg, argparse.Namespace(action="models", fixture=True, runs=None, baseline=None,
                                              out_dir=tmp / "o"))
            self._run(cfg, argparse.Namespace(action="ablation", fixture=True, out_dir=tmp / "o"))
            self._run(cfg, argparse.Namespace(action="efficiency", fixture=True, repeats=1, out_dir=tmp / "o"))
            self.assertFalse(any((tmp / n).exists() for n in ("m.md", "a.md", "e.md")))


if __name__ == "__main__":
    unittest.main()
