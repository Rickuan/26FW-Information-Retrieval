"""`rank-report summary`：把成員 A 的排序實驗整理成一份摘要（`[paths] ranking_summary_report`）。負責人：A。

只讀已產生的結果，不重新計算指標或檢定：

| 節 | 讀取的數值（CSV） | 連結的完整報表 | 產生指令 |
|---|---|---|---|
| 模型比較 | `{eval_dir}/tables/rank_models.csv` | `[paths] models_report` | `rank-report models` |
| 欄位消融 | `{eval_dir}/tables/rank_ablation.csv` | `[paths] ablation_report` | `rank-report ablation` |
| k1 掃描 | `{sensitivity_dir}/k1_{model}/k1_sweep.csv` | `[paths] k1_sweep_report` | `rank-report k1-sweep` |
| 效率 | `{eval_dir}/efficiency.csv` | `[paths] efficiency_report` | `rank-report efficiency` |

結果總表（`[paths] results_report`）只放連結。任一輸入缺少 → `SummaryInputError`，列出全部缺少的檔案與要先執行的指令。
結論句由數字依固定句型產生（只陳述數字），不寫 git hash 與時間戳。效率數字隨機器與負載變動，摘要因此不要求
逐位元組重現。
"""

from __future__ import annotations

import csv
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from qe_ir.core import api
from qe_ir.evaluation import evaluate as ev
from qe_ir.experiments import rank_experiments as rx

CMD = "uv run python src/main.py rank-report"


class SummaryInputError(Exception):
    """缺少摘要需要的已產生結果。"""


# ---------- 輸入 ----------

def input_paths(cfg: Any) -> dict[str, dict[str, Path | str]]:
    """各節的 CSV、完整報表與產生指令；另含 results（只需報表，供連結）。"""
    settings = ev.eval_settings(cfg)
    tables = Path(settings["eval_dir"]) / "tables"
    model, _, _ = rx.k1_sweep_settings(cfg)
    return {
        "models": {"csv": tables / "rank_models.csv", "report": cfg.path("paths", "models_report"),
                   "cmd": f"{CMD} models"},
        "ablation": {"csv": tables / "rank_ablation.csv", "report": cfg.path("paths", "ablation_report"),
                     "cmd": f"{CMD} ablation"},
        "k1": {"csv": cfg.path("rank_report", "sensitivity_dir") / f"k1_{model}" / "k1_sweep.csv",
               "report": cfg.path("paths", "k1_sweep_report"), "cmd": f"{CMD} k1-sweep"},
        "efficiency": {"csv": Path(settings["eval_dir"]) / "efficiency.csv",
                       "report": cfg.path("paths", "efficiency_report"), "cmd": f"{CMD} efficiency"},
        "results": {"report": cfg.path("paths", "results_report"), "cmd": f"{CMD} results"},
    }


def check_inputs(paths: Mapping[str, Mapping[str, Any]]) -> None:
    """全部檢查完再報錯，一次列出所有缺少的檔案與指令。"""
    missing = []
    for spec in paths.values():
        for key in ("csv", "report"):
            if key in spec and not Path(spec[key]).is_file():
                missing.append(f"- 找不到 {spec[key]}：請先執行 `{spec['cmd']}`（不加 --fixture、--out-dir）")
    if missing:
        raise SummaryInputError("缺少已產生的結果，摘要只讀不重算：\n" + "\n".join(missing))


def read_table(path: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """`rank_models.csv`／`rank_ablation.csv` → {run_name: {metric: {value, delta, adj_p, is_sig}}}。"""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    with Path(path).open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            out.setdefault(r["run_name"], {})[r["metric"]] = {
                "value": float(r["value"]),
                "delta": float(r["delta"]) if r["delta"] else None,
                "adj_p": float(r["adj_p"]) if r["adj_p"] else None,
                "is_sig": r["is_sig"] == "true"}
    if not out:
        raise SummaryInputError(f"{path} 沒有資料列")
    return out


def read_k1_sweep(path: Path) -> dict[float, dict[str, float]]:
    """`k1_sweep.csv` → {k1: {metric: value}}（依 k1 由小到大）。"""
    with Path(path).open(encoding="utf-8", newline="") as fh:
        rows = {float(r["k1"]): {k: float(v) for k, v in r.items() if k not in ("k1", "run_name")}
                for r in csv.DictReader(fh)}
    if not rows:
        raise SummaryInputError(f"{path} 沒有資料列")
    return dict(sorted(rows.items()))


def read_efficiency(path: Path) -> dict[str, float]:
    with Path(path).open(encoding="utf-8", newline="") as fh:
        return {r["item"]: float(r["value"]) for r in csv.DictReader(fh)}


# ---------- 格式 ----------

def _model(run_name: str) -> str:
    return run_name.split("__")[1]


def _cell(m: Mapping[str, Any]) -> str:
    if m["delta"] is None:
        return f"{m['value']:.4f}"
    return f"{m['value']:.4f} ({m['delta']:+.4f}{'*' if m['is_sig'] else ''})"


def _join(items: Sequence[str]) -> str:
    return "、".join(items)


def _link(target: Path, out: Path) -> str:
    rel = Path(os.path.relpath(Path(target).resolve(), Path(out).resolve().parent)).as_posix()
    return f"[{Path(target).name}]({rel})"


def _metrics(map_depth: int) -> list[tuple[str, str]]:
    """(CSV 指標名, 顯示名)：三個檢定指標。"""
    return [("ndcg@10", "nDCG@10"), ("recall@100", "Recall@100"), (f"map@{map_depth}", "MAP")]


def section_models(table: Mapping[str, Mapping[str, Mapping[str, Any]]], settings: Mapping[str, Any],
                   link: str) -> list[str]:
    metrics = _metrics(int(settings["map_depth"]))
    runs = rx.sort_runs(table)
    baseline = next(r for r in runs if table[r]["ndcg@10"]["delta"] is None)
    lines = ["## 1. 模型比較", "",
             "| model | " + " | ".join(lbl for _, lbl in metrics) + " | judged@10 |",
             "|---|" + "---|" * (len(metrics) + 1)]
    for r in runs:
        name = _model(r) + ("（baseline）" if r == baseline else "")
        lines.append(f"| {name} | " + " | ".join(_cell(table[r][m]) for m, _ in metrics)
                     + f" | {table[r]['judged@10']['value']:.4f} |")
    best = []
    for m, lbl in metrics:
        top = max(round(table[r][m]["value"], 4) for r in runs)
        best.append(f"{lbl} {_join([_model(r) for r in runs if round(table[r][m]['value'], 4) == top])}（{top:.4f}）")
    sig = []
    for r in runs:
        if r == baseline:
            continue
        ds = [table[r][m] for m, _ in metrics]
        up, down = sum(d["is_sig"] and d["delta"] > 0 for d in ds), sum(d["is_sig"] and d["delta"] < 0 for d in ds)
        if up == len(ds):
            sig.append(f"{_model(r)} 皆顯著較高")
        elif down == len(ds):
            sig.append(f"{_model(r)} 皆顯著較低")
        else:
            sig.append(f"{_model(r)} 顯著較高 {up} 個、顯著較低 {down} 個、無顯著差異 {len(ds) - up - down} 個")
    judged = [table[r]["judged@10"]["value"] for r in runs]
    lines += ["", f"- 各指標最高：{'；'.join(best)}。",
              f"- 相對 {_model(baseline)}，{len(metrics)} 個指標中：{'；'.join(sig)}"
              f"（{settings['sig_test']} 配對、{settings['mtc_method']} 校正、α = {settings['alpha']}；"
              "括號內為 Δ，`*` 表示顯著）。",
              f"- 限制：未標註文件視為不相關，各 model 的 judged@10 不同（{min(judged):.4f}～{max(judged):.4f}）；"
              "condensed-list 對照見完整報表。",
              "", f"完整報表：{link}", ""]
    return lines


def section_ablation(table: Mapping[str, Mapping[str, Mapping[str, Any]]], cfg: Any,
                     settings: Mapping[str, Any], link: str) -> list[str]:
    metrics = _metrics(int(settings["map_depth"]))
    dataset = next(iter(table)).split("__")[0]
    weights = cfg.get("rank", "field_weights")
    exps = rx.ablation_experiments(cfg, dataset=dataset)
    models = [m for m in rx.ABLATION_MODELS if rx.full_run_name(dataset, m, weights) in table]
    if not models:
        raise SummaryInputError("rank_ablation.csv 沒有 bm25f 的完整版 run；請重跑 `rank-report ablation`")
    by_field = {(e["model"], rx.removed_field(e)): e["run_name"] for e in exps if e["run_name"] in table}
    head = ["移除欄位"] + [f"{m} Δ{lbl}" for m in models for _, lbl in metrics]
    lines = ["## 2. 欄位消融（敏感度分析）", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for f in api.FIELDS:
        cells = []
        for m in models:
            run = by_field.get((m, f))
            for metric, _ in metrics:
                d = table[run][metric] if run else None
                cells.append("—" if d is None else f"{d['delta']:+.4f}{'*' if d['is_sig'] else ''}")
        lines.append(f"| {f} | " + " | ".join(cells) + " |")
    facts = []
    for m in models:
        drops = sorted((table[run]["ndcg@10"]["delta"], f) for (mm, f), run in by_field.items() if mm == m)
        if not drops:
            continue
        (d0, f0), rest = drops[0], [d for d, _ in drops[1:]]
        fact = f"{m} 移除 `{f0}` 時 nDCG@10 變化最大（{d0:+.4f}）"
        if rest:
            fact += f"，其餘欄位介於 {min(rest):+.4f}～{max(rest):+.4f}"
        facts.append(fact)
    full_w = _join(f"{f} {weights[f]:g}" for f in api.FIELDS)
    lines += ["", f"- {'；'.join(facts)}。",
              f"- Δ 為與同一 model 完整版（{full_w}）之差；每個 model × 指標一個 {settings['mtc_method']} family，"
              "`*` 表示顯著。",
              "- 限制：敏感度分析，不改主表；idf 仍取自包含全部欄位的 contents，消融只改變 tf 的加權。",
              "", f"完整報表：{link}", ""]
    return lines


def section_k1(sweep: Mapping[float, Mapping[str, float]], models_table: Mapping[str, Mapping[str, Any]],
               cfg: Any, settings: Mapping[str, Any], link: str) -> list[str]:
    model, ref, _ = rx.k1_sweep_settings(cfg)
    metrics = _metrics(int(settings["map_depth"]))
    by_model = {_model(r): v for r, v in models_table.items()}
    for m in (model, ref):
        if m not in by_model:
            raise SummaryInputError(f"rank_models.csv 沒有 {m}；請重跑 `{CMD} models`")
    fixed_k1 = float(cfg.get("rank", "k1"))
    ref_v = {m: by_model[ref][m]["value"] for m, _ in metrics}
    fixed_v = {m: by_model[model][m]["value"] for m, _ in metrics}
    best = {m: max(sweep, key=lambda k: (sweep[k][m], -k)) for m, _ in metrics}

    def cell(v: float, m: str) -> str:
        return f"{v:.4f} ({v - ref_v[m]:+.4f})"

    lines = [f"## 3. {model} 的 k1 掃描（敏感度分析）", "",
             "| 設定 | " + " | ".join(lbl for _, lbl in metrics) + " |", "|---|" + "---|" * len(metrics),
             f"| {model}，k1 = {fixed_k1:g}（主表） | " + " | ".join(cell(fixed_v[m], m) for m, _ in metrics) + " |",
             f"| {model}，各指標最佳 k1 | "
             + " | ".join(f"{cell(sweep[best[m]][m], m)}，k1 = {best[m]:g}" for m, _ in metrics) + " |",
             f"| {ref}（主表，k1 = {fixed_k1:g}） | " + " | ".join(f"{ref_v[m]:.4f}" for m, _ in metrics) + " |"]
    k1s = list(sweep)
    edge = [lbl for m, lbl in metrics if best[m] == k1s[-1]]
    lines += ["", f"- 括號內為與 {ref}（主表）之差。掃描 k1 = {k1s[0]:g}～{k1s[-1]:g}（{len(k1s)} 個值），"
              "b 與欄位權重固定。",
              f"- k1 = {fixed_k1:g} 時與 {ref} 之差為 "
              + _join(f"{fixed_v[m] - ref_v[m]:+.4f}（{lbl}）" for m, lbl in metrics)
              + f"；各指標最佳 k1 為 {_join(f'{best[m]:g}（{lbl}）' for m, lbl in metrics)}，此時差為 "
              + _join(f"{sweep[best[m]][m] - ref_v[m]:+.4f}（{lbl}）" for m, lbl in metrics) + "。"]
    if edge:
        lines.append(f"- {_join(edge)} 的最佳值落在掃描上限 k1 = {k1s[-1]:g}。")
    lines += ["- 限制：最佳 k1 以全部測試 query 的 qrels 選出（沒有驗證集），結果偏樂觀，只作敏感度證據，"
              "不取代主表；最佳 k1 與 bm25f_b 的檢定為單一比較、未校正，見完整報表。",
              "", f"完整報表：{link}", ""]
    return lines


def section_efficiency(eff: Mapping[str, float], link: str) -> list[str]:
    models = [m for m in api.MODELS if f"query_latency_p50_{m}" in eff]
    lines = ["## 4. 效率", "", "| model | p50 (ms) | p95 (ms) | mean (ms) |", "|---|---|---|---|"]
    for m in models:
        lines.append(f"| {m} | {eff[f'query_latency_p50_{m}']:.3f} | {eff[f'query_latency_p95_{m}']:.3f} | "
                     f"{eff[f'query_latency_mean_{m}']:.3f} |")
    p50 = [eff[f"query_latency_p50_{m}"] for m in models]
    p95 = [eff[f"query_latency_p95_{m}"] for m in models]
    lines += ["", f"- 四個 model 的 p50 介於 {min(p50):.3f}～{max(p50):.3f} ms、p95 介於 {min(p95):.3f}～{max(p95):.3f} ms"
              f"（{eff['queries']:.0f} 個 query × {eff['latency_repeats']:.0f} 輪，暖機後，含斷詞）。",
              f"- 索引：{eff['num_docs']:.0f} 篇文件、詞彙 {eff['vocab_size']:.0f}、{eff['index_size']:.1f} MiB；"
              f"建索引 {eff['index_build_time']:.1f} s（記憶體內）。",
              "- 限制：單次量測，數字隨機器與負載變動，只在同一台機器上比較；機器規格見完整報表。",
              "", f"完整報表：{link}", ""]
    return lines


def build_summary(cfg: Any, out: Path) -> str:
    paths = input_paths(cfg)
    check_inputs(paths)
    settings = ev.eval_settings(cfg)
    models_table = read_table(paths["models"]["csv"])
    links = {k: _link(v["report"], out) for k, v in paths.items()}
    lines = ["# 排序實驗摘要", "",
             f"> 由 `{CMD} summary` 產生，勿手改。只整理各報表已產生的結果，不重新計算；細節與完整數字以各節連結的"
             f"報表為準。排序模型與 QE 的結果總表見 {links['results']}。", ""]
    lines += section_models(models_table, settings, links["models"])
    lines += section_ablation(read_table(paths["ablation"]["csv"]), cfg, settings, links["ablation"])
    lines += section_k1(read_k1_sweep(paths["k1"]["csv"]), models_table, cfg, settings, links["k1"])
    lines += section_efficiency(read_efficiency(paths["efficiency"]["csv"]), links["efficiency"])
    return "\n".join(lines).rstrip("\n") + "\n"


def run_summary(cfg: Any, args) -> int:
    out = Path(args.out) if args.out else cfg.path("paths", "ranking_summary_report")
    try:
        md = build_summary(cfg, out)
    except (SummaryInputError, ValueError) as exc:
        print(f"rank-report summary：{exc}", file=sys.stderr)
        return 2
    except KeyError as exc:
        print(f"rank-report summary：結果檔缺少 {exc}；請重跑對應的 rank-report 指令（見本模組說明）", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(md)
    print(f"已寫出 {out}")
    return 0
