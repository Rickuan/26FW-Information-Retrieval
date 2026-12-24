"""`qe_ir/experiments/rank_summary.py` 測試：`rank-report summary` 只讀已產生的結果。"""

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
from qe_ir.experiments import rank_experiments as rx
from qe_ir.experiments import rank_summary as rs
from qe_ir.core.testing import test_config

METRICS = ("ndcg@10", "recall@100", "map@1000")


def _with(cfg, **sections):
    import copy

    from qe_ir.core.config import Config

    data = copy.deepcopy(cfg.data)
    for sec, kv in sections.items():
        data.setdefault(sec, {}).update(kv)
    return Config(data, cfg.root)


def _write_rows(path: Path, rows) -> None:
    """rows：(run_name, metric, value, delta 或 None, is_sig)。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(rx.CSV_FIELDS)
        for name, metric, value, delta, sig in rows:
            p = "" if delta is None else "0.01"
            w.writerow([name, metric, f"{value:.6f}", "" if delta is None else f"{delta:.6f}", p, p,
                        "" if delta is None else ("true" if sig else "false")])


def _models_rows():
    vals = {"bm25": 0.70, "vsm": 0.57, "bm25f_a": 0.74, "bm25f_b": 0.76}
    names = {m: n for n in rx.model_runs(test_config()) for m in [n.split("__")[1]]}
    rows = []
    for m, v in vals.items():
        base = m == "bm25"
        for metric in (*METRICS, "judged@10"):
            d = None if base else v - vals["bm25"]
            rows.append((names[m], metric, v, d, metric != "judged@10" and not base))
    return rows


def _ablation_rows(cfg):
    weights = cfg.get("rank", "field_weights")
    rows = []
    for m in rx.ABLATION_MODELS:
        rows += [(rx.full_run_name("wands", m, weights), metric, 0.75, None, False) for metric in METRICS]
    for e in rx.ablation_experiments(cfg):
        d = -0.10 if rx.removed_field(e) == "name" else 0.002
        rows += [(e["run_name"], metric, 0.75 + d, d, d < 0) for metric in METRICS]
    return rows


def _write_inputs(cfg, tmp: Path, skip: str = "") -> None:
    paths = rs.input_paths(cfg)
    if skip != "models":
        _write_rows(paths["models"]["csv"], _models_rows())
    if skip != "ablation":
        _write_rows(paths["ablation"]["csv"], _ablation_rows(cfg))
    if skip != "k1":
        k1 = paths["k1"]["csv"]
        k1.parent.mkdir(parents=True, exist_ok=True)
        with k1.open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["k1", "run_name", *METRICS])
            for k, v in ((0.5, 0.70), (1.2, 0.74), (3.0, 0.77), (8.0, 0.78)):
                w.writerow([k, f"x-k{k}", v, v, v])
    if skip != "efficiency":
        rows = [("num_docs", 10, "count"), ("vocab_size", 20, "count"), ("index_size", 1.5, "MiB"),
                ("index_build_time", 0.2, "s"), ("queries", 5, "count"), ("latency_repeats", 2, "count")]
        for i, m in enumerate(api.MODELS):
            rows += [(f"query_latency_p50_{m}", 1.0 + i, "ms"), (f"query_latency_p95_{m}", 2.0 + i, "ms"),
                     (f"query_latency_mean_{m}", 1.5 + i, "ms")]
        rx.write_efficiency_csv(paths["efficiency"]["csv"], rows)
    for k, spec in paths.items():
        if k != skip:
            Path(spec["report"]).parent.mkdir(parents=True, exist_ok=True)
            Path(spec["report"]).write_text("x\n", encoding="utf-8")


def _cfg(tmp: Path):
    docs = tmp / "docs"
    return _with(test_config(), eval={"eval_dir": str(tmp / "eval")},
                 rank_report={"sensitivity_dir": str(tmp / "sens")},
                 paths={k: str(docs / f"{k}.md") for k in ("models_report", "ablation_report", "k1_sweep_report",
                                                            "efficiency_report", "results_report")}
                 | {"ranking_summary_report": str(docs / "ranking_summary.md")})


class SummaryTest(unittest.TestCase):
    def _run(self, cfg, out=None) -> tuple[int, str]:
        err = io.StringIO()
        with mock.patch("qe_ir.core.config.load_config", return_value=cfg), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = rx.run(argparse.Namespace(action="summary", out=out))
        return rc, err.getvalue()

    def test_writes_summary_in_order_with_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cfg = _cfg(tmp)
            _write_inputs(cfg, tmp)
            rc, err = self._run(cfg)
            self.assertEqual(rc, 0, err)
            md = (tmp / "docs" / "ranking_summary.md").read_text(encoding="utf-8")
        heads = [line for line in md.splitlines() if line.startswith("## ")]
        self.assertEqual([h.split(" ", 2)[2][:4] for h in heads], ["模型比較", "欄位消融", "bm25", "效率"])
        for link in ("models_report.md", "ablation_report.md", "k1_sweep_report.md", "efficiency_report.md",
                     "results_report.md"):
            self.assertIn(f"]({link})", md)  # 同目錄的相對連結
        self.assertNotIn("git", md)
        self.assertIn("vsm 皆顯著較低", md)
        self.assertIn("bm25f_b 皆顯著較高", md)
        self.assertIn("移除 `name` 時 nDCG@10 變化最大（-0.1000）", md)
        self.assertIn("落在掃描上限 k1 = 8", md)
        self.assertIn("偏樂觀", md)
        self.assertIn("p50 介於 1.000～4.000 ms", md)
        self.assertIn("隨機器與負載變動", md)

    def test_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cfg = _cfg(tmp)
            _write_inputs(cfg, tmp)
            out = tmp / "docs" / "ranking_summary.md"
            self.assertEqual(rs.build_summary(cfg, out), rs.build_summary(cfg, out))

    def test_missing_input_names_command(self) -> None:
        for skip, cmd in (("models", "rank-report models"), ("ablation", "rank-report ablation"),
                          ("k1", "rank-report k1-sweep"), ("efficiency", "rank-report efficiency"),
                          ("results", "rank-report results")):
            with self.subTest(skip=skip), tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                cfg = _cfg(tmp)
                _write_inputs(cfg, tmp, skip=skip)
                rc, err = self._run(cfg)
                self.assertEqual(rc, 2)
                self.assertIn(cmd, err)
                self.assertFalse((tmp / "docs" / "ranking_summary.md").exists())

    def test_fixture_tables_from_real_commands(self) -> None:
        """模型比較與消融用正式指令在 fixture 上產生的 CSV（欄位格式與實際一致）。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cfg = _cfg(tmp)
            tables = tmp / "eval" / "tables"
            with mock.patch("qe_ir.core.config.load_config", return_value=cfg), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rx.run(argparse.Namespace(action="models", fixture=True, runs=None, baseline=None,
                                                           out_dir=tables)), 0)
                self.assertEqual(rx.run(argparse.Namespace(action="ablation", fixture=True, out_dir=tables)), 0)
            settings = rx.ev.eval_settings(cfg)
            models = rs.read_table(tables / "rank_models.csv")
            md = "\n".join(rs.section_models(models, settings, "[m](m.md)")
                           + rs.section_ablation(rs.read_table(tables / "rank_ablation.csv"), cfg, settings, "[a](a.md)"))
        self.assertIn("bm25（baseline）", md)
        for f in api.FIELDS:
            self.assertIn(f"| {f} |", md)


if __name__ == "__main__":
    unittest.main()
