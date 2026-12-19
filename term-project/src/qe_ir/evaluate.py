"""評估模組：計算檢索指標（nDCG@10、Recall@100、MAP、judged@10）與輸出逐 query 結果。

對應任務：T06-02～T06-06；輸出契約見 CONTRACTS §2、§7、§10。
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from qe_ir import config as cfg_mod
from qe_ir import data as data_mod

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
    """依分數由高到低、docid 字典序由小到大排序（與 api.sort_key 一致）。"""
    return sorted(items, key=lambda x: (-x[1], x[0]))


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
    nonempty = {q: {d: s for d, s in results.get(q, [])} for q in mapped if results.get(q)}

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
