"""TREC run 檔讀寫、格式驗證與 run meta（T00-04；CONTRACTS §2、§4、§5）。

Run 檔：`output/runs/{run_name}.trec`，每行 `qid Q0 docid rank score tag`（空白分隔）。
- 同一個 qid 的列連續出現；qid 依字串升冪排列。
- 每個 qid 內依 §5 排序：分數（四捨五入到 `api.SCORE_DECIMALS` 位）降冪，同分 docid（字串）升冪；
  rank 從 1 起連續；同一 qid 內 docid 不重複；每個 qid 最多 depth 筆（config `[output] depth`）。
- score 以 `api.SCORE_DECIMALS` 位小數寫出；tag 一律為 run_name。

Run meta：`output/runs/{run_name}.meta.json`，欄位見 `META_KEYS`。

實驗登錄表（T04-02）：`registry_rows()`、`format_registry()` 由 run meta 與成員 B 的 `metrics.csv`（只讀）
產生 `docs/reports/experiments.md`；子命令為 `rank-report registry`（`rank_experiments.py`）。

`run` 子命令：排序模型 run（T02-03）；`--grid` 讀 `[[experiments]]`（T04-03，尚未實作）。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from qe_ir import api

RUN_SUFFIX = ".trec"
META_SUFFIX = ".meta.json"
META_KEYS = ("run_name", "created_at", "git", "seed", "analyzer_ver", "inputs", "config", "extra")
# CONTRACTS §4：{dataset}__{model}__{qe}__{variant}
RUN_NAME = re.compile(r"^[A-Za-z0-9_\-]+__(vsm|bm25|bm25f_a|bm25f_b)__[A-Za-z0-9_\-]+__[A-Za-z0-9_\-.]+$")
_SECRET_KEY = re.compile(r"(key|secret|token|password)", re.I)


class RunFormatError(ValueError):
    """run 檔或 meta 不符合契約。"""


# ---------- run 名稱與路徑 ----------

def check_run_name(run_name: str) -> None:
    """run 名稱必須符合 CONTRACTS §4 且不含空白（會寫進 tag 欄）。"""
    if not RUN_NAME.match(run_name) or "___" in run_name:
        raise RunFormatError(
            f"run 名稱 {run_name!r} 不符合 {{dataset}}__{{model}}__{{qe}}__{{variant}}（CONTRACTS §4）")


def run_path(runs_dir: Path | str, run_name: str) -> Path:
    return Path(runs_dir) / f"{run_name}{RUN_SUFFIX}"


def meta_path(run_file: Path | str) -> Path:
    """`x/{run_name}.trec` → `x/{run_name}.meta.json`。"""
    p = Path(run_file)
    name = p.name[: -len(RUN_SUFFIX)] if p.name.endswith(RUN_SUFFIX) else p.stem
    return p.with_name(name + META_SUFFIX)


# ---------- 寫入 ----------

def format_score(score: float) -> str:
    return f"{score:.{api.SCORE_DECIMALS}f}"


def write_run(
    path: Path | str,
    results: Mapping[str, Iterable[tuple[str, float]]],
    run_name: str,
    depth: int,
) -> Path:
    """寫出 TREC run 檔。

    Args:
        path: 輸出路徑（通常為 `run_path(runs_dir, run_name)`）。
        results: qid → [(docid, score)]，例如 `engine.search(...)` 的結果；順序不拘，
            本函式依 §5 重新排序並截斷為 depth 筆。結果為空的 qid 不寫出任何列。
        run_name: 同時作為 tag。
        depth: 每個 qid 最多寫出幾筆（config `[output] depth`）。
    """
    check_run_name(run_name)
    api.validate_k(depth)
    path = Path(path)
    lines = []
    for qid in sorted(results, key=str):
        qid_s = str(qid)
        if not qid_s or any(c.isspace() for c in qid_s):
            raise RunFormatError(f"qid 不得為空或含空白：{qid!r}")
        ranked = api.rank([(str(d), float(s)) for d, s in results[qid]], depth)
        seen: set[str] = set()
        for rank, (docid, score) in enumerate(ranked, start=1):
            if not docid or any(c.isspace() for c in docid):
                raise RunFormatError(f"docid 不得為空或含空白：{docid!r}")
            if docid in seen:
                raise RunFormatError(f"qid {qid_s} 的 docid {docid} 重複")
            seen.add(docid)
            lines.append(f"{qid_s} Q0 {docid} {rank} {format_score(score)} {run_name}\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")
    return path


# ---------- 讀取與驗證 ----------

def validate_run_lines(lines: Iterable[str], depth: int | None = None, run_name: str | None = None) -> list[str]:
    """回傳所有格式錯誤（空 list 表示合格）。檢查項目見模組 docstring。"""
    errors: list[str] = []
    finished: set[str] = set()     # 已經結束的 qid 區塊
    current: str | None = None
    prev: tuple[float, str] | None = None
    expected_rank = 1
    seen: set[str] = set()
    tags: set[str] = set()
    last_qid: str | None = None
    for no, line in enumerate(lines, start=1):
        cols = line.split()
        if not cols:
            errors.append(f"第 {no} 行：空行")
            continue
        if len(cols) != 6:
            errors.append(f"第 {no} 行：應有 6 欄，實際 {len(cols)} 欄")
            continue
        qid, q0, docid, rank_s, score_s, tag = cols
        if q0 != "Q0":
            errors.append(f"第 {no} 行：第 2 欄應為 Q0，實際為 {q0!r}")
        try:
            rank = int(rank_s)
        except ValueError:
            errors.append(f"第 {no} 行：rank 不是整數：{rank_s!r}")
            continue
        try:
            score = float(score_s)
        except ValueError:
            errors.append(f"第 {no} 行：score 不是數字：{score_s!r}")
            continue
        tags.add(tag)
        if qid != current:
            if current is not None:
                finished.add(current)
            if qid in finished:
                errors.append(f"第 {no} 行：qid {qid} 的列不連續")
            if last_qid is not None and qid < last_qid:
                errors.append(f"第 {no} 行：qid {qid} 未依字串升冪排列（前一個為 {last_qid}）")
            current, last_qid, prev, expected_rank, seen = qid, qid, None, 1, set()
        if rank != expected_rank:
            errors.append(f"第 {no} 行：qid {qid} 的 rank 應為 {expected_rank}，實際為 {rank}")
        expected_rank = rank + 1
        if docid in seen:
            errors.append(f"第 {no} 行：qid {qid} 的 docid {docid} 重複")
        seen.add(docid)
        key = api.sort_key((docid, score))
        if prev is not None and key < prev:
            errors.append(f"第 {no} 行：qid {qid} 未依分數降冪、同分 docid 升冪排列（docid {docid}）")
        prev = key
        if depth is not None and rank > depth:
            errors.append(f"第 {no} 行：qid {qid} 超過深度 {depth}")
    if len(tags) > 1:
        errors.append(f"tag 不一致：{sorted(tags)}")
    if run_name is not None and tags and tags != {run_name}:
        errors.append(f"tag 應為 run 名稱 {run_name!r}，實際為 {sorted(tags)}")
    return errors


def validate_run(path: Path | str, depth: int | None = None) -> list[str]:
    """驗證 run 檔；檔名必須是 `{run_name}.trec`，tag 必須等於 run_name。"""
    path = Path(path)
    errors = []
    run_name = path.name[: -len(RUN_SUFFIX)] if path.name.endswith(RUN_SUFFIX) else None
    if run_name is None:
        errors.append(f"副檔名應為 {RUN_SUFFIX}：{path.name}")
    else:
        try:
            check_run_name(run_name)
        except RunFormatError as exc:
            errors.append(str(exc))
    with path.open(encoding="utf-8") as fh:
        errors += validate_run_lines(fh, depth=depth, run_name=run_name)
    return errors


def read_run(path: Path | str, depth: int | None = None) -> dict[str, list[tuple[str, float]]]:
    """讀取並驗證 run 檔，回傳 qid → [(docid, score)]（依檔案中的 rank 順序）。不合格時 raise。"""
    errors = validate_run(path, depth=depth)
    if errors:
        raise RunFormatError(f"{path} 不符合 run 格式：\n" + "\n".join(errors[:20]))
    out: dict[str, list[tuple[str, float]]] = {}
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            qid, _, docid, _, score, _ = line.split()
            out.setdefault(qid, []).append((docid, float(score)))
    return out


# ---------- meta ----------

def file_sha256(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_info(cwd: Path | str | None = None) -> dict[str, Any]:
    """目前的 git commit 與工作目錄是否有未提交變更（唯讀指令）；不在 git repo 時為 null。"""
    cwd = str(cwd) if cwd is not None else str(Path(__file__).resolve().parent)

    def _git(*args: str) -> str | None:
        try:
            out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        return out.stdout.strip() if out.returncode == 0 else None

    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain") if commit else None
    return {"commit": commit, "dirty": None if status is None else bool(status)}


def redact(obj: Any) -> Any:
    """config 快照去除機密：key 名稱含 key／secret／token／password 的值改為 "<redacted>"，
    但以 `_env` 結尾者（環境變數名稱，例：api_key_env）保留。"""
    if isinstance(obj, Mapping):
        out = {}
        for k, v in obj.items():
            if _SECRET_KEY.search(str(k)) and not str(k).endswith("_env") and not isinstance(v, Mapping):
                out[k] = "<redacted>"
            else:
                out[k] = redact(v)
        return out
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def build_meta(
    run_name: str,
    config: Mapping[str, Any],
    seed: int,
    analyzer_ver: str,
    inputs: Iterable[Path | str],
    root: Path | str | None = None,
    extra: Mapping[str, Any] | None = None,
    now: datetime | None = None,
    git: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """組出 run meta（CONTRACTS §2）：config 快照、git hash、seed、時間、輸入檔 hash、analyzer_ver。

    Args:
        config: 合併後的設定（`Config.data`）；寫入前去除機密。
        inputs: 產生此 run 讀取的檔案（corpus、queries、expansion 等）；記錄 sha256。
        root: inputs 路徑在 meta 中以 root 的相對路徑表示（不在 root 底下則用絕對路徑）。
        extra: 其他資訊（model、qe、λ 等）。
        now、git: 測試用；None 時取目前時間與 `git_info()`。
    """
    check_run_name(run_name)
    root = Path(root).resolve() if root is not None else None
    hashes = {}
    for p in inputs:
        p = Path(p).resolve()
        key = p.as_posix()
        if root is not None and p.is_relative_to(root):
            key = p.relative_to(root).as_posix()
        hashes[key] = file_sha256(p)
    return {
        "run_name": run_name,
        "created_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "git": dict(git) if git is not None else git_info(root),
        "seed": seed,
        "analyzer_ver": analyzer_ver,
        "inputs": dict(sorted(hashes.items())),
        "config": redact(json.loads(json.dumps(config, default=str))),
        "extra": dict(extra or {}),
    }


def validate_meta(meta: Mapping[str, Any]) -> list[str]:
    errors = [f"缺少欄位 {k}" for k in META_KEYS if k not in meta]
    if errors:
        return errors
    if not isinstance(meta["seed"], int) or isinstance(meta["seed"], bool):
        errors.append("seed 必須是整數")
    if not isinstance(meta["analyzer_ver"], str) or not meta["analyzer_ver"]:
        errors.append("analyzer_ver 必須是非空字串")
    if not isinstance(meta["inputs"], Mapping) or not all(
            isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in meta["inputs"].values()):
        errors.append("inputs 必須是 路徑 → sha256")
    if not isinstance(meta["git"], Mapping) or set(meta["git"]) != {"commit", "dirty"}:
        errors.append("git 必須含 commit 與 dirty")
    if not isinstance(meta["config"], Mapping):
        errors.append("config 必須是表格")
    try:
        datetime.fromisoformat(meta["created_at"])
    except (TypeError, ValueError):
        errors.append("created_at 必須是 ISO 8601 時間")
    return errors


def write_meta(run_file: Path | str, meta: Mapping[str, Any]) -> Path:
    """寫出 `{run_name}.meta.json`（UTF-8、key 排序、縮排 2）；不合格時 raise。"""
    errors = validate_meta(meta)
    if errors:
        raise RunFormatError("meta 不合格：" + "；".join(errors))
    path = meta_path(run_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def read_meta(run_file: Path | str) -> dict[str, Any]:
    path = meta_path(run_file)
    meta = json.loads(path.read_text(encoding="utf-8"))
    errors = validate_meta(meta)
    if errors:
        raise RunFormatError(f"{path} 不合格：" + "；".join(errors))
    return meta


# ---------- 實驗登錄表（T04-02） ----------

REGISTRY_METRICS = ("ndcg@10", "recall@100", "map", "judged@10")  # "map" 對應 metrics.csv 的 map@{depth}


def read_metrics_csv(path: Path | str) -> dict[str, dict[str, float]]:
    """讀成員 B 的 `metrics.csv`（`run_name,metric,value`，CONTRACTS §2）→ run → metric → value。"""
    import csv

    out: dict[str, dict[str, float]] = {}
    with Path(path).open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            out.setdefault(row["run_name"], {})[row["metric"]] = float(row["value"])
    return out


def _registry_metric(metrics: Mapping[str, float], name: str) -> float | None:
    if name == "map":
        keys = sorted(k for k in metrics if k.startswith("map"))
        return metrics[keys[0]] if keys else None
    return metrics.get(name)


def _params(meta: Mapping[str, Any]) -> str:
    """關鍵參數的簡短字串：k1、b（bm25 類）、欄位權重（bm25f_*，依 api.FIELDS 順序）、λ（QE）。"""
    extra = meta.get("extra", {})
    rank_cfg = meta.get("config", {}).get("rank", {})
    name_parts = str(meta.get("run_name", "")).split("__")
    model = str(extra.get("model") or (name_parts[1] if len(name_parts) == 4 else ""))
    k1, b = extra.get("k1", rank_cfg.get("k1")), extra.get("b", rank_cfg.get("b"))
    parts = []
    if model.startswith("bm25") and k1 is not None and b is not None:
        parts.append(f"k1={k1:g} b={b:g}")
    weights = extra.get("field_weights") or rank_cfg.get("field_weights")
    if model.startswith("bm25f") and weights:
        parts.append("w=" + "/".join(f"{weights[f]:g}" for f in api.FIELDS if f in weights))
    if extra.get("lambda") is not None:
        parts.append(f"λ={extra['lambda']:g}")
    return " ".join(parts)


def registry_rows(runs_dir: Path | str, metrics_csv: Path | str | None,
                  current_analyzer_ver: str) -> list[dict[str, Any]]:
    """`runs_dir` 中每個 run 一列：meta 摘要、`metrics.csv` 的指標與警示（只讀，不修改任何檔案）。

    警示：缺 meta／meta 不合格、`analyzer_ver` 與目前不符（失效）、git dirty、metrics.csv 沒有此 run、
    run 檔比 metrics.csv 新（指標過期）。
    """
    metrics_path = Path(metrics_csv) if metrics_csv is not None else None
    metrics = read_metrics_csv(metrics_path) if metrics_path and metrics_path.is_file() else {}
    metrics_mtime = metrics_path.stat().st_mtime if metrics_path and metrics_path.is_file() else None
    rows = []
    for run_file in sorted(Path(runs_dir).glob(f"*{RUN_SUFFIX}")):
        name = run_file.name[: -len(RUN_SUFFIX)]
        parts = name.split("__")
        row: dict[str, Any] = {
            "run_name": name, "model": parts[1] if len(parts) == 4 else "", "qe": parts[2] if len(parts) == 4 else "",
            "variant": parts[3] if len(parts) == 4 else "", "created_at": "", "git": "", "analyzer_ver": "",
            "params": "", "warnings": [],
        }
        try:
            meta = read_meta(run_file)
        except FileNotFoundError:
            row["warnings"].append("缺 meta")
            meta = None
        except (ValueError, RunFormatError) as exc:
            row["warnings"].append(f"meta 不合格（{exc}）")
            meta = None
        if meta is not None:
            git = meta["git"]
            row["created_at"] = meta["created_at"]
            row["git"] = str(git.get("commit") or "?")[:7] + ("+" if git.get("dirty") else "")
            row["analyzer_ver"] = meta["analyzer_ver"]
            row["params"] = _params(meta)
            if meta["analyzer_ver"] != current_analyzer_ver:
                row["warnings"].append("analyzer_ver 失效")
            if git.get("dirty"):
                row["warnings"].append("git dirty")
        run_metrics = metrics.get(name)
        for m in REGISTRY_METRICS:
            row[m] = _registry_metric(run_metrics, m) if run_metrics else None
        if run_metrics is None:
            row["warnings"].append("metrics.csv 無此 run")
        elif metrics_mtime is not None and run_file.stat().st_mtime > metrics_mtime:
            row["warnings"].append("指標過期（run 比 metrics.csv 新）")
        rows.append(row)
    return rows


def format_registry(rows: Iterable[Mapping[str, Any]], *, current_analyzer_ver: str,
                    metrics_source: str) -> str:
    """`docs/reports/experiments.md` 的內容（由指令產生，勿手改）。

    內容只取決於 run、meta 與 metrics.csv，不含產生時間：輸入沒變時重新產生不會有 diff。
    """
    rows = list(rows)
    head = ["run", "model", "qe", "variant", "建立時間", "git", "analyzer_ver", "參數",
            "nDCG@10", "Recall@100", "MAP", "judged@10", "警示"]
    lines = [
        "# 實驗登錄表",
        "",
        "> 由 `uv run python src/main.py rank-report registry` 產生，**勿手改**（T04-02）。",
        f"> 目前 `analyzer_ver` `{current_analyzer_ver}`；指標來源 `{metrics_source}`。",
        "> git 欄的 `+` 表示產生 run 時工作目錄有未 commit 的變更。",
        "",
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
    ]
    for r in rows:
        vals = ["—" if r[m] is None else f"{r[m]:.4f}" for m in REGISTRY_METRICS]
        cells = [f"`{r['run_name']}`", r["model"], r["qe"], r["variant"], r["created_at"], r["git"],
                 f"`{r['analyzer_ver']}`" if r["analyzer_ver"] else "", r["params"], *vals,
                 "；".join(r["warnings"]) or "—"]
        lines.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    if not rows:
        lines.append("| （沒有 run） |" + " |" * (len(head) - 1))
    n_warn = sum(1 for r in rows if r["warnings"])
    lines += ["", f"共 {len(rows)} 個 run，{n_warn} 個有警示。"]
    return "\n".join(lines) + "\n"


# ---------- `run` 子命令（T02-03） ----------

HELP = "排序模型 run：以正式引擎檢索 queries，寫出 TREC run 與 meta（--grid 於 T04-03）"


def default_variant(model: str, field_weights: Mapping[str, float]) -> str:
    """CONTRACTS §4 的 variant：vsm、bm25 為 `base`；bm25f_* 為 `w` + 欄位權重（依 api.FIELDS 順序，例 w32211）。"""
    if model.startswith("bm25f"):
        return "w" + "".join(f"{field_weights[f]:g}".replace(".", "p") for f in api.FIELDS)
    return "base"


def add_arguments(parser) -> None:
    parser.add_argument("--model", choices=api.MODELS, required=False, help="排序模型（CONTRACTS §6）")
    parser.add_argument("--variant", default=None, help="run 名稱的 variant（預設：vsm／bm25 為 base，bm25f 為 w+權重）")
    parser.add_argument("--queries", type=Path, default=None, help="queries.tsv（預設 [data] processed_dir/queries.tsv）")
    parser.add_argument("--corpus", type=Path, default=None,
                        help="在記憶體中由此 corpus 建索引（預設載入 [index] dir 下的索引）")
    parser.add_argument("--out-dir", type=Path, default=None, help="run 目錄（預設 [paths] runs_dir）")
    parser.add_argument("--grid", action="store_true", help="依 [[experiments]] 執行（T04-03，尚未實作）")


def run(args) -> int:
    import sys
    import time

    import numpy as np

    from qe_ir.config import load_config
    from qe_ir.data import read_queries
    from qe_ir.index import default_index_dir

    if args.grid:
        print("run --grid 尚未實作（T04-03）", file=sys.stderr)
        return 2
    if not args.model:
        print("請指定 --model", file=sys.stderr)
        return 2
    cfg = load_config()
    queries_path = args.queries or cfg.path("data", "processed_dir") / "queries.tsv"
    weights = cfg.get("rank", "field_weights")
    run_name = f"{cfg.get('data', 'dataset')}__{args.model}__none__{args.variant or default_variant(args.model, weights)}"
    check_run_name(run_name)
    depth = cfg.get("output", "depth")

    t0 = time.perf_counter()
    engine = api.open_engine("index", corpus_path=args.corpus, cfg=cfg)
    t_load = time.perf_counter() - t0
    queries = read_queries(queries_path)
    engine.search({"__warmup__": 1.0}, args.model, k=1)  # impact 陣列在此計算，不算進 query 延遲
    t_impact = time.perf_counter() - t0 - t_load
    results, latency = {}, []
    for q in queries:
        s = time.perf_counter()
        results[q["qid"]] = engine.search_text(q["query"], args.model, k=depth)
        latency.append(time.perf_counter() - s)
    lat = np.asarray(latency) * 1000
    timing = {"load_s": round(t_load, 3), "impact_s": round(t_impact, 3), "queries": len(queries),
              "total_s": round(float(lat.sum()) / 1000, 3), "p50_ms": round(float(np.percentile(lat, 50)), 3),
              "p95_ms": round(float(np.percentile(lat, 95)), 3), "max_ms": round(float(lat.max()), 3)}

    out = run_path(args.out_dir or cfg.path("paths", "runs_dir"), run_name)
    write_run(out, results, run_name, depth)
    if args.corpus is not None:
        inputs, index_info = [queries_path, args.corpus], {"in_memory_from": str(args.corpus)}
    else:
        index_dir = default_index_dir(cfg, engine.analyzer_ver)
        inputs = [queries_path, index_dir / "meta.json"]
        index_info = {"dir": str(index_dir), "corpus_sha256": engine.index.meta.get("corpus", {}).get("sha256")}
    meta = build_meta(run_name, cfg.data, cfg.get("output", "seed"), engine.analyzer_ver, inputs, root=cfg.root,
                      extra={"model": args.model, "qe": "none", "k1": engine.k1, "b": engine.b,
                             "field_weights": engine.field_weights, "depth": depth, "index": index_info,
                             "timing": timing})
    write_meta(out, meta)
    empty = sum(1 for r in results.values() if not r)
    print(f"已寫出 {out}（{len(queries)} 個 query，{empty} 個沒有結果）")
    print(f"載入 {timing['load_s']} s、impact {timing['impact_s']} s；{len(queries)} 個 query 共 {timing['total_s']} s、"
          f"p50 {timing['p50_ms']} ms、p95 {timing['p95_ms']} ms、max {timing['max_ms']} ms")
    return 0

