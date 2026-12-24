"""評估模組：計算檢索指標（nDCG@10、Recall@100、MAP、judged@10）與輸出逐 query 結果。

對應任務：T06-02～T06-06；輸出契約見 CONTRACTS §2、§7、§10。
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from qe_ir.core import api
from qe_ir.core import config as cfg_mod
from qe_ir.data import wands as data_mod
from qe_ir.experiments import runs as runs_mod

HELP = "評估 run 檔（nDCG@10、Recall@100、MAP、judged@10）、顯著性檢定與結果彙整"

Ranked = Sequence[tuple[str, float]]
QrelsDict = dict[str, dict[str, int]]

DEFAULT_EVAL: dict[str, Any] = {
    "binary_threshold": 1,
    "map_depth": 1000,
    "alpha": 0.05,
    "sig_test": "ttest",
    "mtc_method": "holm",
    "win_tie_epsilon": 0.01,
    "eval_dir": "output/eval",
}


def eval_settings(cfg: cfg_mod.Config | None = None) -> dict[str, Any]:
    """讀取 `[eval]` 設定並以 DEFAULT_EVAL 安全回退（不依賴 config.py SCHEMA 擴充）。"""
    c = cfg or cfg_mod.get_config()
    section = c.data.get("eval", {}) if hasattr(c, "data") else {}
    out = dict(DEFAULT_EVAL)
    for key in DEFAULT_EVAL:
        if key in section:
            out[key] = section[key]
    eval_dir = Path(out["eval_dir"])
    if not eval_dir.is_absolute():
        eval_dir = (c.root if hasattr(c, "root") else cfg_mod.PROJECT_ROOT) / eval_dir
    out["eval_dir"] = eval_dir
    return out


def load_qrels_dict(path: Path | str) -> QrelsDict:
    """讀取 TREC 格式 qrels.tsv 為 `{qid: {docid: grade}}`。"""
    out: QrelsDict = {}
    for qid, docid, grade in data_mod.read_qrels(Path(path)):
        out.setdefault(qid, {})[docid] = grade
    return out


def remap_qrels(qrels: Mapping[str, Mapping[str, int]],
                grade_remap: Mapping[int, int] | None) -> QrelsDict:
    """依 `grade_remap`（如 `{2: 3, 1: 1, 0: 0}`）重新映射 qrels 分級；None 時原樣複製。"""
    if not grade_remap:
        return {q: dict(docs) for q, docs in qrels.items()}
    return {
        q: {d: int(grade_remap.get(g, g)) for d, g in docs.items()}
        for q, docs in qrels.items()
    }


def _sorted_docs(items: Ranked) -> list[tuple[str, float]]:
    """依分數（四捨五入至 api.SCORE_DECIMALS 位）降冪、docid 字典序升冪排序（api.sort_key）。"""
    return sorted(items, key=api.sort_key)


def judged_at_k(results: Mapping[str, Ranked],
                qrels: Mapping[str, Mapping[str, int]],
                k: int = 10) -> dict[str, float]:
    """逐 query 計算 top-k 結果中出現在 qrels（含 grade=0）的比例；缺席 query 回傳 0.0。"""
    if k <= 0:
        raise ValueError(f"k 必須為正整數，收到 {k}")
    scores: dict[str, float] = {}
    for qid, judged in qrels.items():
        top_k = _sorted_docs(results.get(qid, []))[:k]
        scores[qid] = sum(1 for docid, _ in top_k if docid in judged) / k
    return scores


def evaluate_run(
    results: Mapping[str, Ranked],
    qrels: Mapping[str, Mapping[str, int]],
    *,
    binary_threshold: int = 1,
    map_depth: int = 1000,
    grade_remap: Mapping[int, int] | None = None,
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """計算單一 run 的整體平均與逐 query 指標（ndcg@10、recall@100、map@{map_depth}、judged@10）。

    - qrels 中所有 query 均納入平均；run 缺席或無正相關文件的 query 計為 0.0。
    - 未標註文件由 ranx 視為不相關（grade = 0）。
    """
    from ranx import Qrels, Run, evaluate

    mapped = remap_qrels(qrels, grade_remap)
    if not mapped:
        metrics = ("ndcg@10", "recall@100", f"map@{map_depth}", "judged@10")
        return {m: 0.0 for m in metrics}, {m: {} for m in metrics}

    graded_qr = Qrels(mapped)
    binary_qr = Qrels({
        q: {d: int(g >= binary_threshold) for d, g in docs.items()}
        for q, docs in mapped.items()
    })
    # D-36: sort by api.sort_key and pass strictly decreasing rank scores to ranx
    # so tie-breaking strictly matches the repository contract.
    nonempty = {
        q: {d: float(len(ranked) - i) for i, (d, _) in enumerate(ranked)}
        for q in mapped
        if (ranked := _sorted_docs(results.get(q, [])))
    }

    map_metric = f"map@{map_depth}"
    per_query: dict[str, dict[str, float]] = {}
    for metric, qr in (("ndcg@10", graded_qr), ("recall@100", binary_qr), (map_metric, binary_qr)):
        per_query[metric] = {q: 0.0 for q in mapped}
        if nonempty:
            ranx_run = Run(nonempty)
            evaluate(qr, ranx_run, metric, make_comparable=True)
            per_query[metric].update({q: float(v) for q, v in ranx_run.scores[metric].items()})

    per_query["judged@10"] = judged_at_k(results, mapped, k=10)
    means = {
        m: float(np.mean([scores.get(q, 0.0) for q in mapped]))
        for m, scores in per_query.items()
    }
    return means, per_query


def filter_condensed_results(
    results: Mapping[str, Ranked],
    qrels: Mapping[str, Mapping[str, int]],
) -> dict[str, list[tuple[str, float]]]:
    """過濾不在 qrels 中的未標註文件（T06-05 condensed-list 前處理）。"""
    filtered: dict[str, list[tuple[str, float]]] = {}
    for qid, judged in qrels.items():
        docs = [(d, s) for d, s in results.get(qid, []) if d in judged]
        if docs:
            filtered[qid] = docs
    return filtered


def evaluate_condensed(
    results: Mapping[str, Ranked],
    qrels: Mapping[str, Mapping[str, int]],
    *,
    binary_threshold: int = 1,
    map_depth: int = 1000,
    grade_remap: Mapping[int, int] | None = None,
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """Condensed-list 評估：移除未標註文件後重算 ndcg@10、recall@100、map@{map_depth}（不含 judged@10）。"""
    condensed = filter_condensed_results(results, qrels)
    means, per_query = evaluate_run(
        condensed,
        qrels,
        binary_threshold=binary_threshold,
        map_depth=map_depth,
        grade_remap=grade_remap,
    )
    means.pop("judged@10", None)
    per_query.pop("judged@10", None)
    return means, per_query


def bootstrap_ci(
    per_query_scores: Mapping[str, float],
    *,
    n_resamples: int = 1000,
    ci: float = 0.95,
    seed: int = 42,
) -> tuple[float, float, float]:
    """對逐 query 分數有放回抽樣計算 `(mean, ci_low, ci_high)`（T06-06）。"""
    if not per_query_scores:
        return 0.0, 0.0, 0.0
    vals = np.asarray([per_query_scores[q] for q in sorted(per_query_scores)], dtype=float)
    mean_val = float(np.mean(vals))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(vals), size=(n_resamples, len(vals)))
    boot_means = vals[idx].mean(axis=1)
    alpha = (1.0 - ci) / 2.0
    low, high = np.quantile(boot_means, [alpha, 1.0 - alpha])
    return mean_val, float(low), float(high)


def write_per_query_csv(
    path: Path | str,
    per_run_scores: Mapping[str, Mapping[str, Mapping[str, float]]],
) -> Path:
    """輸出逐 query 指標 CSV（欄位：`run_name,qid,metric,value`）。"""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["run_name", "qid", "metric", "value"])
        for run_name in sorted(per_run_scores):
            metrics_map = per_run_scores[run_name]
            for metric, qscores in metrics_map.items():
                for qid in sorted(qscores):
                    writer.writerow([run_name, qid, metric, f"{qscores[qid]:.6f}"])
    return out_path


def paired_ttest(base_scores: Sequence[float], target_scores: Sequence[float]) -> float:
    """雙尾 paired t-test；若樣本數不足或差異全為 0 則回傳 1.0。"""
    from scipy import stats

    if len(base_scores) != len(target_scores):
        raise ValueError("base_scores 與 target_scores 長度必須相同")
    if len(base_scores) < 2:
        return 1.0
    diffs = np.asarray(target_scores, dtype=float) - np.asarray(base_scores, dtype=float)
    if np.allclose(diffs, 0.0):
        return 1.0
    _, p_val = stats.ttest_rel(target_scores, base_scores)
    if np.isnan(p_val):
        return 1.0
    return float(p_val)


def fisher_randomization_test(
    base_scores: Sequence[float],
    target_scores: Sequence[float],
    *,
    n_resamples: int = 10000,
    seed: int = 42,
) -> float:
    """雙尾配對 Fisher randomization test（固定 seed、10,000 次符號置換）。"""
    if len(base_scores) != len(target_scores):
        raise ValueError("base_scores 與 target_scores 長度必須相同")
    diffs = np.asarray(target_scores, dtype=float) - np.asarray(base_scores, dtype=float)
    if len(diffs) == 0 or np.allclose(diffs, 0.0):
        return 1.0
    obs = abs(float(np.mean(diffs)))
    rng = np.random.default_rng(seed)
    signs = rng.choice((-1.0, 1.0), size=(n_resamples, len(diffs)))
    perm_means = np.abs((signs * diffs).mean(axis=1))
    exceed = int(np.sum(perm_means >= obs - 1e-12))
    return float((exceed + 1) / (n_resamples + 1))


def holm_bonferroni(p_values: Sequence[float]) -> list[float]:
    """Holm-Bonferroni 逐步多重比較校正，依原順序回傳校正後 p-value。"""
    m = len(p_values)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [1.0] * m
    prev = 0.0
    for rank, idx in enumerate(order):
        val = min(1.0, max(prev, (m - rank) * float(p_values[idx])))
        adjusted[idx] = val
        prev = val
    return adjusted


def significance_test(
    baseline_per_query: Mapping[str, float],
    targets_per_query: Mapping[str, Mapping[str, float]],
    *,
    method: str = "ttest",
    mtc_method: str = "holm",
    alpha: float = 0.05,
    n_resamples: int = 10000,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """對多個目標 run 執行與 baseline 的配對顯著性檢定與多重比較校正。"""
    if method not in ("ttest", "fisher"):
        raise ValueError(f"不支援的 sig_test 方法：{method!r}")
    if mtc_method not in ("holm", "none"):
        raise ValueError(f"不支援的 mtc_method：{mtc_method!r}")

    qids = sorted(baseline_per_query)
    base_vec = [float(baseline_per_query[q]) for q in qids]
    target_names = sorted(targets_per_query)
    raw_ps: list[float] = []
    deltas: list[float] = []

    for name in target_names:
        t_map = targets_per_query[name]
        if set(t_map) != set(baseline_per_query):
            raise ValueError(f"run {name!r} 的 qid 集合與 baseline 不一致")
        t_vec = [float(t_map[q]) for q in qids]
        deltas.append(float(np.mean(t_vec) - np.mean(base_vec)) if qids else 0.0)
        if method == "ttest":
            raw_ps.append(paired_ttest(base_vec, t_vec))
        else:
            raw_ps.append(fisher_randomization_test(base_vec, t_vec, n_resamples=n_resamples, seed=seed))

    adj_ps = holm_bonferroni(raw_ps) if mtc_method == "holm" else list(raw_ps)
    return [
        {
            "run_name": name,
            "delta": delta,
            "raw_p": raw_p,
            "adj_p": adj_p,
            "is_sig": bool(adj_p < alpha),
        }
        for name, delta, raw_p, adj_p in zip(target_names, deltas, raw_ps, adj_ps)
    ]


def evaluate_runs(
    run_paths: Sequence[Path | str],
    qrels: Mapping[str, Mapping[str, int]],
    *,
    depth: int = 1000,
    binary_threshold: int = 1,
    map_depth: int = 1000,
    grade_remap: Mapping[int, int] | None = None,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, dict[str, float]]]]:
    """批次讀取並評估多個 `.trec` run 檔，回傳 `(means_by_run, per_query_by_run)`。"""
    means_by_run: dict[str, dict[str, float]] = {}
    per_query_by_run: dict[str, dict[str, dict[str, float]]] = {}
    for p in run_paths:
        path = Path(p)
        run_name = path.stem
        res = runs_mod.read_run(path, depth=depth)
        means, per_q = evaluate_run(
            res,
            qrels,
            binary_threshold=binary_threshold,
            map_depth=map_depth,
            grade_remap=grade_remap,
        )
        means_by_run[run_name] = means
        per_query_by_run[run_name] = per_q
    return means_by_run, per_query_by_run


def write_metrics_csv(
    path: Path | str,
    means_by_run: Mapping[str, Mapping[str, float]],
) -> Path:
    """輸出整體指標彙整 CSV（欄位：`run_name,metric,value`）。"""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["run_name", "metric", "value"])
        for run_name in sorted(means_by_run):
            for metric, val in means_by_run[run_name].items():
                writer.writerow([run_name, metric, f"{val:.6f}"])
    return out_path


def format_markdown_table(
    means_by_run: Mapping[str, Mapping[str, float]],
    per_query_by_run: Mapping[str, Mapping[str, dict[str, float]]],
    *,
    baseline: str | None = None,
    primary_metric: str = "ndcg@10",
    sig_method: str = "ttest",
    mtc_method: str = "holm",
    alpha: float = 0.05,
    seed: int = 42,
) -> str:
    """產生含 Δ 與顯著性標記（`*`）的 Markdown 比較表。"""
    if not means_by_run:
        return ""
    sample_metrics = list(next(iter(means_by_run.values())).keys())
    sig_map: dict[str, dict[str, Any]] = {}
    has_base = baseline is not None and baseline in means_by_run
    if has_base:
        assert baseline is not None
        base_pq = per_query_by_run[baseline][primary_metric]
        targets = {
            r: per_query_by_run[r][primary_metric]
            for r in means_by_run
            if r != baseline
        }
        if targets:
            for row in significance_test(
                base_pq,
                targets,
                method=sig_method,
                mtc_method=mtc_method,
                alpha=alpha,
                seed=seed,
            ):
                sig_map[row["run_name"]] = row

    headers = ["run_name", *sample_metrics]
    if has_base:
        headers.append(f"Δ {primary_metric}")
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for run_name in sorted(means_by_run):
        vals = [f"{means_by_run[run_name][m]:.4f}" for m in sample_metrics]
        if has_base:
            if run_name == baseline:
                vals.append("baseline")
            else:
                row = sig_map[run_name]
                star = "*" if row["is_sig"] else ""
                vals.append(f"{row['delta']:+.4f}{star}")
        lines.append("| " + " | ".join([run_name, *vals]) + " |")
    return "\n".join(lines)


def _parse_grade_map(spec: str | None) -> dict[int, int] | None:
    if not spec:
        return None
    parts = [int(x.strip()) for x in spec.split(",")]
    if len(parts) != 3:
        raise ValueError(f"--grade-map 必須為三個整數（Exact,Partial,Irrelevant），收到 {spec!r}")
    return {2: parts[0], 1: parts[1], 0: parts[2]}


def add_arguments(parser) -> None:
    parser.add_argument("--runs", nargs="+", default=None, help="要評估的 .trec run 檔路徑（預設掃描 runs_dir）")
    parser.add_argument("--qrels", default=None, help="qrels.tsv 路徑（預設讀 config [data] processed_dir）")
    parser.add_argument("--baseline", default=None, help="作為顯著性比較基準的 run_name")
    parser.add_argument("--out-dir", default=None, help="輸出目錄（預設讀 config [eval] eval_dir）")
    parser.add_argument("--grade-map", default=None, help="分級重映射 Exact,Partial,Irrelevant（例：3,1,0）")
    parser.add_argument("--sig-test", choices=("ttest", "fisher"), default=None, help="顯著性檢定方法")
    parser.add_argument("--mtc", choices=("holm", "none"), default=None, help="多重比較校正方法")
    parser.add_argument("--condensed", action="store_true", help="同時輸出 condensed-list 評估（移除未標註文件）")
    parser.add_argument("--bootstrap", action="store_true", help="計算並顯示主指標 nDCG@10 之 95%% Bootstrap 信賴區間")
    parser.add_argument("--fixture", action="store_true", help="使用 fixtures/ 下的 qrels 與 runs 執行")


def run(args) -> int:
    import sys

    cfg = cfg_mod.get_config()
    ecfg = eval_settings(cfg)
    depth = int(cfg.get("output", "depth"))
    seed = int(cfg.get("output", "seed"))

    if args.fixture:
        fx = cfg.path("paths", "fixtures_dir")
        qrels_path = Path(args.qrels) if args.qrels else fx / "processed" / "qrels.tsv"
        run_paths = [Path(p) for p in args.runs] if args.runs else sorted((fx / "runs").glob("*.trec"))
    else:
        qrels_path = Path(args.qrels) if args.qrels else cfg.path("data", "processed_dir") / "qrels.tsv"
        run_paths = [Path(p) for p in args.runs] if args.runs else sorted(cfg.path("paths", "runs_dir").glob("*.trec"))

    if not qrels_path.exists():
        print(f"找不到 qrels 檔：{qrels_path}", file=sys.stderr)
        return 2
    if not run_paths:
        print("找不到任何 .trec run 檔", file=sys.stderr)
        return 2

    qrels = load_qrels_dict(qrels_path)
    grade_remap = _parse_grade_map(args.grade_map)
    means_by_run, per_query_by_run = evaluate_runs(
        run_paths,
        qrels,
        depth=depth,
        binary_threshold=int(ecfg["binary_threshold"]),
        map_depth=int(ecfg["map_depth"]),
        grade_remap=grade_remap,
    )

    out_dir = Path(args.out_dir) if args.out_dir else ecfg["eval_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    write_per_query_csv(out_dir / "per_query.csv", per_query_by_run)
    write_metrics_csv(out_dir / "metrics.csv", means_by_run)

    baseline = args.baseline
    if baseline is None:
        baseline = next((r for r in sorted(means_by_run) if "__bm25__none__" in r), None)

    md = format_markdown_table(
        means_by_run,
        per_query_by_run,
        baseline=baseline,
        sig_method=args.sig_test or ecfg["sig_test"],
        mtc_method=args.mtc or ecfg["mtc_method"],
        alpha=float(ecfg["alpha"]),
        seed=seed,
    )
    (out_dir / "summary.md").write_text(md + "\n", encoding="utf-8")
    print(md)

    if args.condensed:
        c_means: dict[str, dict[str, float]] = {}
        c_pq: dict[str, dict[str, dict[str, float]]] = {}
        for p in run_paths:
            res = runs_mod.read_run(p, depth=depth)
            cm, cpq = evaluate_condensed(
                res,
                qrels,
                binary_threshold=int(ecfg["binary_threshold"]),
                map_depth=int(ecfg["map_depth"]),
                grade_remap=grade_remap,
            )
            c_means[Path(p).stem] = cm
            c_pq[Path(p).stem] = cpq
        write_metrics_csv(out_dir / "metrics_condensed.csv", c_means)
        c_md = format_markdown_table(
            c_means,
            c_pq,
            baseline=baseline,
            sig_method=args.sig_test or ecfg["sig_test"],
            mtc_method=args.mtc or ecfg["mtc_method"],
            alpha=float(ecfg["alpha"]),
            seed=seed,
        )
        print("\n### Condensed-list\n" + c_md)

    if args.bootstrap:
        print("\n### Bootstrap 95% CI (ndcg@10)")
        for run_name in sorted(per_query_by_run):
            mean_v, low_v, high_v = bootstrap_ci(per_query_by_run[run_name]["ndcg@10"], seed=seed)
            print(f"- {run_name}: {mean_v:.4f} [{low_v:.4f}, {high_v:.4f}]")
    return 0
