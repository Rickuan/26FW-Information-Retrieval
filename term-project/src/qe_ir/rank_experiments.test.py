"""`qe_ir/rank_experiments.py` 測試（T04-01）：只用 fixture。"""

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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qe_ir import api
from qe_ir import evaluate as ev
from qe_ir import rank_experiments as rx
from qe_ir import runs as runs_mod
from qe_ir.testing import test_config

BASE = "fixture__bm25__none__base"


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
            with mock.patch("qe_ir.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            self.assertTrue((Path(tmp) / "rank_ablation.csv").is_file())
            self.assertTrue((Path(tmp) / "rank_ablation.md").is_file())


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
        with mock.patch("qe_ir.config.load_config", return_value=test_config()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rx.run(args), 2)

    def test_fixture_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(action="efficiency", fixture=True, repeats=1, out_dir=Path(tmp))
            with mock.patch("qe_ir.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            self.assertTrue((Path(tmp) / "efficiency.csv").is_file())
            self.assertTrue((Path(tmp) / "tables" / "efficiency.md").is_file())


class InputTest(unittest.TestCase):
    def test_experiment_runs(self) -> None:
        cfg = mock.Mock(data={"experiments": [
            {"run_name": "wands__bm25__none__base", "model": "bm25", "qe": "none"},
            {"run_name": "wands__bm25__rocchio__lam05", "model": "bm25", "qe": "rocchio"},
            {"run_name": "wands__vsm__none__base", "model": "vsm", "qe": "none"}]})
        self.assertEqual(rx.experiment_runs(cfg), ["wands__bm25__none__base", "wands__vsm__none__base"])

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
            with mock.patch("qe_ir.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            self.assertTrue((Path(tmp) / "rank_models.csv").is_file())
            self.assertIn("nDCG@10", (Path(tmp) / "rank_models.md").read_text(encoding="utf-8"))

    def test_registry_from_fixture_runs_and_b_metrics(self) -> None:
        """T04-02 DoD：以 B 的 `eval --fixture` 產生真的 fixture metrics.csv，再產生登錄表。"""
        with tempfile.TemporaryDirectory() as tmp:
            eval_args = argparse.Namespace(runs=None, qrels=None, baseline=None, out_dir=tmp, grade_map=None,
                                           sig_test=None, mtc=None, condensed=False, bootstrap=False, fixture=True)
            with mock.patch("qe_ir.config.get_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ev.run(eval_args), 0)
            out = Path(tmp) / "experiments.md"
            args = argparse.Namespace(action="registry", fixture=True, runs_dir=None,
                                      metrics=Path(tmp) / "metrics.csv", out=out)
            with mock.patch("qe_ir.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(args), 0)
            md = out.read_text(encoding="utf-8")
            metrics = runs_mod.read_metrics_csv(Path(tmp) / "metrics.csv")
        self.assertIn("# 實驗登錄表", md)
        for name in ("fixture__bm25__none__base", "fixture__bm25__rocchio__lam05"):
            self.assertIn(f"`{name}`", md)
            self.assertIn(f"{metrics[name]['ndcg@10']:.4f}", md)
        self.assertNotIn("metrics.csv 無此 run", md)

    def test_registry_fixture_requires_out(self) -> None:
        args = argparse.Namespace(action="registry", fixture=True, runs_dir=None, metrics=None, out=None)
        with mock.patch("qe_ir.config.load_config", return_value=test_config()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rx.run(args), 2)

    def test_bad_baseline_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(action="models", fixture=True, runs=None, baseline="x", out_dir=Path(tmp))
            with mock.patch("qe_ir.config.load_config", return_value=test_config()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rx.run(args), 2)


if __name__ == "__main__":
    unittest.main()
