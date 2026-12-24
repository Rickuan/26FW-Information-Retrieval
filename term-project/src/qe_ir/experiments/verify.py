"""`verify` 子命令：Pyserini 驗證（T02-06）、baseline 健全性檢查（T02-07）。負責人：A。

T02-06（plans/T02-ranking.md §4、D-15）：

- Pyserini 以 pretokenized 模式建索引：每篇文件的 contents 為正式引擎的索引詞（`doc_vector`，即
  `analyze(contents)`）以空白串接。k1、b 同 config `[rank]`。
- **比對用的分數取自 Lucene 本身**：Pyserini（Anserini）回傳的分數會四捨五入到 4 位小數，並把同分的文件
  依 docid 以 1e-6 的間隔錯開（ScoreTiesAdjusterReranker），同分資訊因此消失。所以在同一個 Pyserini 索引上，
  直接以 Lucene `IndexSearcher` + `BM25Similarity(k1, b)` 查詢，query 的組法與 Anserini 的 bag-of-words 相同
  （每個詞一個 TermQuery，boost = 詞頻，等同 `search_text`）。Lucene BM25 省略常數 (k1+1)，比對前乘回去，
  兩邊的同分規則（6 位小數）才一致。另以 Pyserini API 的結果檢查：依 Lucene 原始分數降冪、完全同分依 docid
  排序後，名次必須與 Pyserini 的輸出相同（`pyserini_api_consistency`）。
- 比對（`pyserini_compare.csv`，CONTRACTS §2、§9-2）：兩邊結果先以 `api.sort_key` 重新排序（同分規則一致）
  再截取 top-k；逐 query 計算 top-10／top-100 重疊率、Kendall τ-b（top-100 交集，任一邊同分的文件對不算一致
  也不算不一致）、nDCG@10（ranx）；另記錄同分比例。門檻取自 config `[verify]`；**未達只標示，不當成失敗**。
- 診斷：把正式引擎的文件長度換成 Lucene 1 byte 有損編碼（SmallFloat.intToByte4）後重算，確認差異來源。

T02-07（plans/T02-ranking.md §5）：`verify sanity` 檢查 baseline run（輸出 `sanity.csv`）：
- run 格式、`analyzer_ver` 是否為目前版本、覆蓋率（沒有結果、不足 depth 筆的 query）；
- 指標：nDCG@10（分級）、Recall@100、MAP（依 `[eval] binary_threshold` 二元化）以 ranx 計算
  （交給 ranx 前依 `api.sort_key` 排序並換成名次分數，D-36），
  judged@10 自行計算（top-10 中有標註的比例，除以 10）；與 Pyserini run 並列；
- 評估流程自我檢查：oracle run（依 qrels grade 排序）的 nDCG@10 在有相關文件的 query 上必須為 1；
  隨機 run（seed 取自 `[output] seed`）為下限，我方必須高於它；
- 列出與 Pyserini 的 nDCG@10 相差 > `[verify] ndcg10_query_diff` 的 query 供人工檢查；
- FAIL（exit 1）：格式錯誤、analyzer_ver 不符、oracle ≠ 1、我方不高於隨機。D-15 未達只標示（同 T02-06）。

Pyserini 只在 verify 分組（本機）安裝；需要時以 `uv run --group verify python src/main.py verify pyserini` 執行。
本模組在沒有 Pyserini／Java 時仍可匯入，純 Python 的比對函式不依賴它們。
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from qe_ir.core import api

HELP = "驗證：pyserini（BM25 與 Pyserini 比對，T02-06）／sanity（baseline 健全性檢查，T02-07）"

Ranked = list[tuple[str, float]]


# ---------- 比對指標（純 Python） ----------

def resort(results: Sequence[tuple[str, float]], k: int | None = None) -> Ranked:
    """以 `api.sort_key` 重新排序（分數四捨五入到 6 位後降冪、同分 docid 升冪），可截取前 k 筆。"""
    ranked = sorted(((str(d), float(s)) for d, s in results), key=api.sort_key)
    return ranked if k is None else ranked[:k]


def overlap(a: Ranked, b: Ranked, k: int) -> float | None:
    """top-k 重疊率 |A∩B| / max(|A|, |B|)；兩邊都沒有結果時為 None（不列入平均）。"""
    sa, sb = {d for d, _ in a[:k]}, {d for d, _ in b[:k]}
    if not sa and not sb:
        return None
    return len(sa & sb) / max(len(sa), len(sb))


def kendall_tau_b(a: Ranked, b: Ranked, k: int = 100) -> float | None:
    """top-k 交集上的 Kendall τ-b，以兩邊的分數（四捨五入到 6 位）計算。

    任一邊同分的文件對不算一致也不算不一致（τ-b）；交集少於 2 篇或某一邊全部同分時為 None。
    """
    sa = {d: round(s, api.SCORE_DECIMALS) for d, s in a[:k]}
    sb = {d: round(s, api.SCORE_DECIMALS) for d, s in b[:k]}
    common = sorted(set(sa) & set(sb))
    n = len(common)
    if n < 2:
        return None
    x = [sa[d] for d in common]
    y = [sb[d] for d in common]
    concordant = discordant = ties_x = ties_y = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx, dy = x[i] - x[j], y[i] - y[j]
            if dx == 0:
                ties_x += 1
            if dy == 0:
                ties_y += 1
            if dx * dy > 0:
                concordant += 1
            elif dx * dy < 0:
                discordant += 1
    pairs = n * (n - 1) // 2
    denom = math.sqrt((pairs - ties_x) * (pairs - ties_y))
    return None if denom == 0 else (concordant - discordant) / denom


def tie_ratio(results: Ranked, k: int = 100) -> float | None:
    """top-k 中與其他文件同分（6 位小數）的文件比例；沒有結果時為 None。"""
    top = results[:k]
    if not top:
        return None
    counts = Counter(round(s, api.SCORE_DECIMALS) for _, s in top)
    return sum(1 for _, s in top if counts[round(s, api.SCORE_DECIMALS)] > 1) / len(top)


# ---------- Lucene 文件長度的有損編碼（org.apache.lucene.util.SmallFloat） ----------

def _long_to_int4(i: int) -> int:
    num_bits = i.bit_length()
    if num_bits < 4:
        return i
    shift = num_bits - 4
    return ((i >> shift) & 0x07) | ((shift + 1) << 3)


def _int4_to_long(i: int) -> int:
    bits, shift = i & 0x07, (i >> 3) - 1
    return bits if shift == -1 else (bits | 0x08) << shift


_NUM_FREE_VALUES = 255 - _long_to_int4(2**31 - 1)  # = 24：長度 < 24 時編碼無損


def int_to_byte4(i: int) -> int:
    return i if i < _NUM_FREE_VALUES else _NUM_FREE_VALUES + _long_to_int4(i - _NUM_FREE_VALUES)


def byte4_to_int(b: int) -> int:
    return b if b < _NUM_FREE_VALUES else _NUM_FREE_VALUES + _int4_to_long(b - _NUM_FREE_VALUES)


def lucene_doc_len(doc_len: np.ndarray) -> np.ndarray:
    """Lucene BM25 實際使用的文件長度：byte4ToInt(intToByte4(len))。"""
    table = {int(n): byte4_to_int(int_to_byte4(int(n))) for n in np.unique(doc_len)}
    return np.vectorize(table.__getitem__, otypes=[np.int64])(doc_len) if len(doc_len) else doc_len


# ---------- Pyserini（verify 分組） ----------

def pyserini_available() -> bool:
    """以 find_spec 判斷，不 import（import pyserini 會啟動 JVM）。"""
    return importlib.util.find_spec("pyserini") is not None and shutil.which("java") is not None


def ensure_java_home() -> None:
    """pyjnius 需要 JAVA_HOME；未設定時由 PATH 上的 java 推得（.../bin/java → ...）。"""
    if not os.environ.get("JAVA_HOME") and (java := shutil.which("java")):
        os.environ["JAVA_HOME"] = str(Path(java).resolve().parents[1])


def write_collection(engine: Any, out_dir: Path) -> Path:
    """JsonCollection：每篇 `{"id", "contents"}`，contents 為索引詞（依字母排序，各重複 tf 次）以空白串接。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "docs.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for docid in engine.docids():
            vec = engine.doc_vector(docid)
            text = " ".join(t for t in sorted(vec) for _ in range(vec[t]))
            fh.write(json.dumps({"id": docid, "contents": text}, ensure_ascii=False) + "\n")
    return path


def build_pyserini_index(collection_dir: Path, index_dir: Path, threads: int) -> None:
    ensure_java_home()
    if index_dir.exists():
        shutil.rmtree(index_dir)
    cmd = [sys.executable, "-m", "pyserini.index.lucene", "-collection", "JsonCollection",
           "-input", str(collection_dir), "-index", str(index_dir), "-generator", "DefaultLuceneDocumentGenerator",
           "-threads", str(threads), "-pretokenized", "-optimize"]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=os.environ.copy())
    if proc.returncode != 0:
        raise RuntimeError(f"Pyserini 建索引失敗（exit {proc.returncode}）：\n{proc.stderr[-2000:]}")


def pyserini_search(index_dir: Path, queries: Mapping[str, list[str]], k1: float, b: float, k: int,
                    threads: int) -> dict[str, Ranked]:
    """以 WhitespaceAnalyzer 查詢 pretokenized 索引；queries 為 qid → analyze 後的 token。"""
    ensure_java_home()
    from pyserini.search.lucene import LuceneSearcher  # 必須先於 jnius：pyserini 在 JVM 啟動前設定 classpath
    from jnius import autoclass  # isort: skip

    searcher = LuceneSearcher(str(index_dir))
    searcher.set_bm25(k1, b)
    searcher.set_analyzer(autoclass("org.apache.lucene.analysis.core.WhitespaceAnalyzer")())
    qids = [q for q, toks in queries.items() if toks]
    hits = searcher.batch_search([" ".join(queries[q]) for q in qids], qids, k=k, threads=threads)
    out: dict[str, Ranked] = {q: [] for q in queries}
    for q in qids:
        out[q] = [(h.docid, float(h.score)) for h in hits.get(q, [])]
    searcher.close()
    return out


# ---------- 比對 ----------

def ranx_run(results: Mapping[str, Ranked], qids: Sequence[str]) -> dict[str, dict[str, float]]:
    """轉成 ranx 的輸入：先以 `api.sort_key` 排序，再以名次換算的遞減分數（n − rank）取代原分數（D-36）。

    ranx 依分數重排且排序不穩定：同分文件的順序不保證是契約的 docid 升冪，只差 6 位小數以下的分數
    也會依原始 float 排序。換成名次分數後，ranx 的順序與引擎、run 檔一致。
    """
    out: dict[str, dict[str, float]] = {}
    for q in qids:
        ranked = resort(results.get(q, []))
        n = len(ranked)
        out[q] = {d: float(n - r) for r, (d, _) in enumerate(ranked)}
    return out


def ndcg10(results: Mapping[str, Ranked], qrels: Mapping[str, Mapping[str, int]]) -> dict[str, float]:
    """逐 query nDCG@10（ranx，線性 gain）；沒有結果的 query 為 0。只計算 qrels 中的 query。"""
    from ranx import Qrels, Run, evaluate

    qr = Qrels({q: dict(v) for q, v in qrels.items()})
    run = Run(ranx_run(results, list(qrels)))
    evaluate(qr, run, "ndcg@10", make_comparable=True)
    return {q: float(v) for q, v in run.scores["ndcg@10"].items()}


def compare_runs(ours: Mapping[str, Ranked], theirs: Mapping[str, Ranked],
                 qrels: Mapping[str, Mapping[str, int]] | None = None) -> tuple[dict[str, float], list[dict]]:
    """逐 query 比對（兩邊先以相同規則重新排序），回傳 (彙總, 逐 query 明細)。"""
    per_query = []
    for q in sorted(set(ours) | set(theirs)):
        a, b = resort(ours.get(q, [])), resort(theirs.get(q, []))
        per_query.append({"qid": q, "n_ours": len(a), "n_theirs": len(b),
                          "top10_overlap": overlap(a, b, 10), "top100_overlap": overlap(a, b, 100),
                          "kendall_tau": kendall_tau_b(a, b, 100),
                          "tie_ratio_ours": tie_ratio(a), "tie_ratio_theirs": tie_ratio(b)})

    def agg(key: str) -> dict[str, float]:
        vals = [r[key] for r in per_query if r[key] is not None]
        return {f"{key}_mean": float(np.mean(vals)) if vals else float("nan"),
                f"{key}_min": float(np.min(vals)) if vals else float("nan"),
                f"{key}_n": float(len(vals))}

    summary: dict[str, float] = {"queries": float(len(per_query))}
    for key in ("top10_overlap", "top100_overlap", "kendall_tau", "tie_ratio_ours", "tie_ratio_theirs"):
        summary.update(agg(key))
    if qrels is not None:
        n_ours, n_theirs = ndcg10(ours, qrels), ndcg10(theirs, qrels)
        for r in per_query:
            r["ndcg10_ours"], r["ndcg10_theirs"] = n_ours.get(r["qid"]), n_theirs.get(r["qid"])
        summary["ndcg10_ours"] = float(np.mean(list(n_ours.values())))
        summary["ndcg10_pyserini"] = float(np.mean(list(n_theirs.values())))
        summary["ndcg10_delta"] = summary["ndcg10_ours"] - summary["ndcg10_pyserini"]
    return summary, per_query


def threshold_flags(summary: Mapping[str, float], cfg: Any) -> dict[str, float]:
    """D-15：達到為 1、未達為 0（只標示，不當成失敗）。"""
    v = lambda key: cfg.get("verify", key)  # noqa: E731
    flags = {
        "pass_top10_overlap": summary["top10_overlap_mean"] >= v("top10_overlap_min"),
        "pass_top100_overlap": summary["top100_overlap_mean"] >= v("top100_overlap_min"),
        "pass_kendall_tau": summary["kendall_tau_mean"] >= v("kendall_tau_min"),
    }
    if "ndcg10_delta" in summary:
        flags["pass_ndcg10_delta"] = abs(summary["ndcg10_delta"]) <= v("ndcg10_delta_max")
    return {k: float(bool(x)) for k, x in flags.items()}


def _lucene_classes():
    """Lucene 類別（必須在 import pyserini 之後才啟動 JVM，classpath 才含 Anserini／Lucene）。"""
    ensure_java_home()
    import pyserini.search.lucene  # noqa: F401  設定 classpath
    from jnius import autoclass, cast  # isort: skip

    names = {
        "File": "java.io.File", "FSDirectory": "org.apache.lucene.store.FSDirectory",
        "DirectoryReader": "org.apache.lucene.index.DirectoryReader",
        "IndexSearcher": "org.apache.lucene.search.IndexSearcher",
        "BM25Similarity": "org.apache.lucene.search.similarities.BM25Similarity",
        "Builder": "org.apache.lucene.search.BooleanQuery$Builder", "Occur": "org.apache.lucene.search.BooleanClause$Occur",
        "TermQuery": "org.apache.lucene.search.TermQuery", "Term": "org.apache.lucene.index.Term",
        "BoostQuery": "org.apache.lucene.search.BoostQuery",
    }
    classes = {k: autoclass(v) for k, v in names.items()}
    classes["cast"] = cast
    return classes


def lucene_search(index_dir: Path, queries: Mapping[str, list[str]], k1: float, b: float, k: int) -> dict[str, Ranked]:
    """在 Pyserini 建的索引上直接以 Lucene BM25 查詢；回傳的分數已乘上 (k1+1)，與 CONTRACTS §6 同尺度。"""
    L = _lucene_classes()
    directory = L["FSDirectory"].open(L["File"](str(index_dir)).toPath())
    reader = L["cast"]("org.apache.lucene.index.IndexReader", L["DirectoryReader"].open(directory))
    searcher = L["IndexSearcher"](reader)  # cast：避免 jnius 選到 IndexReaderContext 的建構子
    searcher.setSimilarity(L["BM25Similarity"](float(k1), float(b)))
    stored = searcher.storedFields()
    out: dict[str, Ranked] = {}
    for qid, toks in queries.items():
        if not toks:
            out[qid] = []
            continue
        builder = L["Builder"]()
        for term, tf in Counter(toks).items():
            builder.add(L["BoostQuery"](L["TermQuery"](L["Term"]("contents", term)), float(tf)), L["Occur"].SHOULD)
        hits = searcher.search(builder.build(), k).scoreDocs
        out[qid] = [(stored.document(h.doc).get("id"), float(h.score) * (k1 + 1)) for h in hits]
    reader.close()
    return out


def api_consistency(raw: Mapping[str, Ranked], api_results: Mapping[str, Ranked], k: int = 100) -> float:
    """Pyserini API 的名次 = Lucene 原始分數降冪、完全同分依 docid 字串升冪 的名次？回傳一致的 query 比例。

    Anserini 先依原始分數排序，再把分數四捨五入到 4 位並以 1e-6 錯開同分者，所以名次只由原始分數決定。
    """
    same = 0
    for q, hits in api_results.items():
        expect = sorted(raw.get(q, []), key=lambda x: (-x[1], x[0]))[:k]
        same += [d for d, _ in expect] == [d for d, _ in hits[:k]]
    return same / len(api_results) if api_results else float("nan")


def write_compare_csv(path: Path, query_set: str, rows: Mapping[str, float]) -> Path:
    """`query_set,metric,value`（CONTRACTS §2）；保留其他 query_set 的既有列，取代同一 query_set 的列。"""
    kept = []
    if path.is_file():
        with path.open(encoding="utf-8", newline="") as fh:
            kept = [r for r in csv.DictReader(fh) if r["query_set"] != query_set]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["query_set", "metric", "value"])
        for r in kept:
            w.writerow([r["query_set"], r["metric"], r["value"]])
        for metric, value in rows.items():
            w.writerow([query_set, metric, f"{value:.6f}" if isinstance(value, float) else value])
    return path


# ---------- 子命令 ----------

def read_qrels(path: Path) -> dict[str, dict[str, int]]:
    """qrels.tsv（TREC：`qid 0 docid grade`）→ qid → docid → grade。"""
    out: dict[str, dict[str, int]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            qid, _, docid, grade = line.split()
            out.setdefault(qid, {})[docid] = int(grade)
    return out


def _query_set(cfg: Any, name: str) -> dict[str, Any]:
    """fixture 或 wands 的引擎、queries、qrels 與 Pyserini 工作目錄。"""
    from qe_ir.data.wands import read_queries
    from qe_ir.engine.index import default_index_dir

    version = api.analyzer_ver()
    if name == "fixture":
        fx = cfg.path("paths", "fixtures_dir") / "processed"
        engine = api.open_engine("index", corpus_path=fx / "corpus.jsonl", cfg=cfg)
        work = cfg.path("index", "dir") / "fixture" / version / "pyserini"
    else:
        fx = cfg.path("data", "processed_dir")
        engine = api.open_engine("index", cfg=cfg)
        work = default_index_dir(cfg, version) / "pyserini"
    return {"engine": engine, "queries": read_queries(fx / "queries.tsv"),
            "qrels": read_qrels(fx / "qrels.tsv"), "work": work, "dataset": name}


def run_pyserini(cfg: Any, name: str, rebuild: bool = False) -> dict[str, float]:
    """建（或重用）Pyserini 索引、兩邊檢索、比對並寫入 CSV 與 Pyserini run；回傳 CSV 的列。"""
    from qe_ir.experiments import runs

    qs = _query_set(cfg, name)
    engine, work = qs["engine"], qs["work"]
    depth, threads = cfg.get("output", "depth"), cfg.get("verify", "threads")
    t0 = time.perf_counter()
    if rebuild or not (work / "lucene").is_dir():
        write_collection(engine, work / "collection")
        build_pyserini_index(work / "collection", work / "lucene", threads)
    t_index = time.perf_counter() - t0
    tokens = {q["qid"]: api.analyze(q["query"]) for q in qs["queries"]}
    t1 = time.perf_counter()
    theirs = lucene_search(work / "lucene", tokens, engine.k1, engine.b, depth)
    t_search = time.perf_counter() - t1
    api_hits = pyserini_search(work / "lucene", tokens, engine.k1, engine.b, depth, threads)
    ours = {q["qid"]: engine.search_text(q["query"], "bm25", k=depth) for q in qs["queries"]}
    summary, per_query = compare_runs(ours, theirs, qs["qrels"])
    rows: dict[str, float] = {**summary, **threshold_flags(summary, cfg)}
    rows["pyserini_api_consistency"] = api_consistency(theirs, api_hits)
    rows["ndcg10_pyserini_api"] = float(np.mean(list(ndcg10(api_hits, qs["qrels"]).values())))
    # 診斷：正式引擎改用 Lucene 編碼後的文件長度
    lucene_len = lucene_doc_len(engine.index.fields["contents"].doc_len)
    diag_engine = engine.with_bm25_doc_len(lucene_len)
    diag = {q["qid"]: diag_engine.search_text(q["query"], "bm25", k=depth) for q in qs["queries"]}
    dsum, _ = compare_runs(diag, theirs, None)
    for key in ("top10_overlap_mean", "top100_overlap_mean", "kendall_tau_mean"):
        rows[f"lucene_len_{key}"] = dsum[key]
    rows["doc_len_changed_by_lucene_ratio"] = float(np.mean(lucene_len != engine.index.fields["contents"].doc_len))
    rows["pyserini_index_s"], rows["pyserini_search_s"] = t_index, t_search

    out_dir = cfg.path("verify", "dir")
    write_compare_csv(out_dir / "pyserini_compare.csv", name, rows)
    run_name = f"{name}__bm25__none__pyserini"  # Lucene 原始分數 × (k1+1)，即比對所用的結果
    runs.write_run(out_dir / f"{run_name}.trec", theirs, run_name, depth)
    with (out_dir / f"pyserini_per_query__{name}.json").open("w", encoding="utf-8") as fh:
        json.dump(per_query, fh, ensure_ascii=False, indent=1)
    return rows


# ---------- T02-07 健全性檢查 ----------

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"


class SanityError(ValueError):
    """健全性檢查無法進行（例：run 的 meta 沒有記錄索引位置）；訊息說明如何修正。"""


def _docids_from_meta(meta: Mapping[str, Any], run_file: Path) -> list[str]:
    """由 run meta 的 `extra.index.dir` 讀出產生該 run 的索引的 docid（隨機 run 需要全部 docid）。"""
    index_dir = (meta.get("extra") or {}).get("index", {}).get("dir")
    if not index_dir:
        raise SanityError(
            f"{run_file.name} 的 meta 沒有記錄索引位置（extra.index.dir），可能不是由磁碟索引產生"
            "（例如以 --corpus 在記憶體中建索引）；請先執行 `index build`，再以 `run --model bm25` 重新產生 run")
    path = Path(index_dir) / "docids.json"
    if not path.is_file():
        raise SanityError(f"{run_file.name} 的 meta 指向的索引 {index_dir} 找不到 docids.json；請重新執行 `index build`")
    return json.loads(path.read_text(encoding="utf-8"))


def judged_at_k(results: Mapping[str, Ranked], qrels: Mapping[str, Mapping[str, int]], k: int = 10) -> dict[str, float]:
    """逐 query：top-k 中出現在 qrels（任何 grade，含 0）的文件數 / k；沒有結果為 0。"""
    return {q: sum(1 for d, _ in resort(results.get(q, []), k) if d in judged) / k for q, judged in qrels.items()}


def oracle_run(qrels: Mapping[str, Mapping[str, int]]) -> dict[str, Ranked]:
    """依 grade 排序的理想 run（只含 grade > 0 的文件；分數 = grade）。"""
    return {q: [(d, float(g)) for d, g in sorted(v.items(), key=lambda x: (-x[1], x[0])) if g > 0]
            for q, v in qrels.items()}


def random_run(docids: Sequence[str], qids: Sequence[str], depth: int, seed: int) -> dict[str, Ranked]:
    """每個 query 從全部文件隨機取 depth 篇（固定 seed），分數遞減。"""
    rng = np.random.default_rng(seed)
    docids = list(docids)
    out = {}
    for q in qids:
        pick = rng.choice(len(docids), size=min(depth, len(docids)), replace=False)
        out[q] = [(docids[i], float(depth - r)) for r, i in enumerate(pick.tolist())]
    return out


def effectiveness(results: Mapping[str, Ranked], qrels: Mapping[str, Mapping[str, int]],
                  threshold: int) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """(平均, 逐 query)：nDCG@10（分級）、Recall@100、MAP（grade ≥ threshold 為相關）、judged@10。

    平均是對 qrels 中的全部 query（沒有結果或沒有相關文件的 query 以 0 計入）。
    """
    from ranx import Qrels, Run, evaluate

    graded = Qrels({q: dict(v) for q, v in qrels.items()})
    binary = Qrels({q: {d: int(g >= threshold) for d, g in v.items()} for q, v in qrels.items()})

    nonempty = ranx_run(results, [q for q in qrels if results.get(q)])
    per: dict[str, dict[str, float]] = {}
    for metric, qr in (("ndcg@10", graded), ("recall@100", binary), ("map", binary)):
        per[metric] = {q: 0.0 for q in qrels}  # 沒有結果的 query 為 0（ranx 不接受全空的 run）
        if nonempty:
            run = Run(nonempty)
            evaluate(qr, run, metric, make_comparable=True)
            per[metric].update({q: float(v) for q, v in run.scores[metric].items()})
    per["judged@10"] = judged_at_k(results, qrels, 10)
    means = {m: float(np.mean([v.get(q, 0.0) for q in qrels])) for m, v in per.items()}
    return means, per


def read_run_any(path: Path) -> dict[str, Ranked]:
    from qe_ir.experiments import runs

    return runs.read_run(path)


def sanity(cfg: Any, name: str) -> tuple[list[tuple[str, str, str, Any]], list[tuple[str, str, str]]]:
    """回傳 (csv 列 [(run, metric, value)], 檢查結果 [(status, check, detail)])。"""
    from qe_ir.experiments import runs
    from qe_ir.data.wands import read_queries

    depth, seed = cfg.get("output", "depth"), cfg.get("output", "seed")
    threshold = cfg.get("eval", "binary_threshold")
    checks: list[tuple[str, str, str]] = []
    if name == "fixture":
        fx = cfg.path("paths", "fixtures_dir") / "processed"
        engine = api.open_engine("index", corpus_path=fx / "corpus.jsonl", cfg=cfg)
        queries = read_queries(fx / "queries.tsv")
        ours = {q["qid"]: engine.search_text(q["query"], "bm25", k=depth) for q in queries}
        checks.append((PASS, "run", "fixture：以正式引擎即時產生"))
        docids = engine.docids()
    else:
        fx = cfg.path("data", "processed_dir")
        queries = read_queries(fx / "queries.tsv")
        run_file = runs.run_path(cfg.path("paths", "runs_dir"), f"{name}__bm25__none__base")
        errors = runs.validate_run(run_file, depth=depth)
        checks.append((FAIL if errors else PASS, "run 格式", f"{run_file.name}：{len(errors)} 個錯誤"))
        meta = runs.read_meta(run_file)
        same_ver = meta["analyzer_ver"] == api.analyzer_ver()
        checks.append((PASS if same_ver else FAIL, "analyzer_ver",
                       f"run {meta['analyzer_ver']}，目前 {api.analyzer_ver()}"))
        ours = runs.read_run(run_file)
        docids = _docids_from_meta(meta, run_file)
    qrels = read_qrels(fx / "qrels.tsv")
    qids = [q["qid"] for q in queries]

    empty = [q for q in qids if not ours.get(q)]
    short = [q for q in qids if 0 < len(ours.get(q, [])) < depth]
    checks.append((WARN if empty else PASS, "沒有結果的 query", " ".join(empty) or "無"))
    rows: list[tuple[str, str, Any]] = [("ours", "queries", len(qids)), ("ours", "queries_no_results", len(empty)),
                                        ("ours", f"queries_lt_{depth}", len(short))]

    systems = {"ours": ours, "oracle": oracle_run(qrels), "random": random_run(docids, qids, depth, seed)}
    pys_file = cfg.path("verify", "dir") / f"{name}__bm25__none__pyserini.trec"
    if pys_file.is_file():
        systems["pyserini"] = read_run_any(pys_file)
    else:
        checks.append((SKIP, "Pyserini run", f"{pys_file} 不存在（先執行 verify pyserini）"))
    per_query = {}
    for sys_name, res in systems.items():
        means, per_query[sys_name] = effectiveness(res, qrels, threshold)
        rows += [(sys_name, m, v) for m, v in means.items()]

    has_rel = [q for q, v in qrels.items() if any(g >= 1 for g in v.values())]
    oracle_min = min((per_query["oracle"]["ndcg@10"][q] for q in has_rel), default=float("nan"))
    checks.append((PASS if oracle_min > 1 - 1e-9 else FAIL, "oracle nDCG@10 = 1",
                   f"有相關文件的 {len(has_rel)} 個 query，最小值 {oracle_min:.6f}"))
    o, r = dict((m, v) for s, m, v in rows if s == "ours"), dict((m, v) for s, m, v in rows if s == "random")
    beats = o["ndcg@10"] > r["ndcg@10"] and o["map"] > r["map"]
    checks.append((PASS if beats else FAIL, "高於隨機 run",
                   f"nDCG@10 {o['ndcg@10']:.4f} vs {r['ndcg@10']:.4f}；MAP {o['map']:.4f} vs {r['map']:.4f}"))
    if "pyserini" in systems:
        limit = cfg.get("verify", "ndcg10_query_diff")
        diffs = {q: per_query["ours"]["ndcg@10"].get(q, 0) - per_query["pyserini"]["ndcg@10"].get(q, 0) for q in qids}
        big = sorted((q for q, d in diffs.items() if abs(d) > limit), key=lambda q: -abs(diffs[q]))
        checks.append((WARN if big else PASS, f"與 Pyserini 的 nDCG@10 相差 > {limit}",
                       " ".join(f"{q}({diffs[q]:+.3f})" for q in big) or "無"))
        rows.append(("check", "queries_ndcg10_diff_gt_limit", len(big)))
        d15 = _d15_flags(cfg, name)
        if d15:
            ok = all(d15.values())
            checks.append((PASS if ok else WARN, "D-15（pyserini_compare.csv）",
                           "四項皆達到" if ok else "未達：" + "、".join(k for k, v in d15.items() if not v)
                           + "（停下調查並回報，不自動判定失敗）"))
    rows.append(("check", "fail_count", sum(1 for c in checks if c[0] == FAIL)))
    return [(name, s, m, v) for s, m, v in rows], checks


def _d15_flags(cfg: Any, name: str) -> dict[str, bool]:
    path = cfg.path("verify", "dir") / "pyserini_compare.csv"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {r["metric"][5:]: float(r["value"]) == 1.0 for r in csv.DictReader(fh)
                if r["query_set"] == name and r["metric"].startswith("pass_")}


def write_sanity_csv(path: Path, rows: list[tuple[str, str, str, Any]]) -> Path:
    """`query_set,run,metric,value`；取代同一 query_set 的既有列。"""
    sets = {r[0] for r in rows}
    kept = []
    if path.is_file():
        with path.open(encoding="utf-8", newline="") as fh:
            kept = [r for r in csv.DictReader(fh) if r["query_set"] not in sets]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["query_set", "run", "metric", "value"])
        for r in kept:
            w.writerow([r["query_set"], r["run"], r["metric"], r["value"]])
        for qs, run_name, metric, value in rows:
            w.writerow([qs, run_name, metric, f"{value:.6f}" if isinstance(value, float) else value])
    return path


def add_arguments(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("pyserini", help="BM25 與 Pyserini 比對（需 uv run --group verify）")
    p.add_argument("--query-set", choices=("fixture", "wands", "all"), default="all")
    p.add_argument("--rebuild", action="store_true", help="重建 Pyserini 索引")
    p = sub.add_parser("sanity", help="baseline 健全性檢查（T02-07）")
    p.add_argument("--query-set", choices=("fixture", "wands", "all"), default="all")


def run(args: argparse.Namespace) -> int:
    from qe_ir.core.config import load_config

    if args.action == "sanity":
        return _run_sanity(load_config(), args)
    if not pyserini_available():
        print("需要 Pyserini 與 Java：uv sync --group verify，並以 uv run --group verify 執行", file=sys.stderr)
        return 2
    cfg = load_config()
    names = ("fixture", "wands") if args.query_set == "all" else (args.query_set,)
    for name in names:
        rows = run_pyserini(cfg, name, args.rebuild)
        print(f"== {name} ==")
        for key in ("top10_overlap", "top100_overlap", "kendall_tau"):
            print(f"  {key}: mean {rows[key + '_mean']:.4f}  min {rows[key + '_min']:.4f}"
                  f"  （Lucene 長度診斷 mean {rows['lucene_len_' + key + '_mean']:.4f}）")
        print(f"  nDCG@10: ours {rows['ndcg10_ours']:.4f}  pyserini {rows['ndcg10_pyserini']:.4f}"
              f"  Δ {rows['ndcg10_delta']:+.4f}（Pyserini API 原樣輸出 {rows['ndcg10_pyserini_api']:.4f}）")
        print(f"  Pyserini API 名次 = Lucene 原始分數的名次：{rows['pyserini_api_consistency']:.1%} 的 query")
        print(f"  同分比例（top-100）：ours {rows['tie_ratio_ours_mean']:.3f}  pyserini {rows['tie_ratio_theirs_mean']:.3f}；"
              f"長度被 Lucene 編碼改變的文件 {rows['doc_len_changed_by_lucene_ratio']:.1%}")
        flags = {k: rows[k] for k in rows if k.startswith("pass_")}
        print("  D-15：" + "、".join(f"{k[5:]} {'達到' if v else '未達'}" for k, v in flags.items())
              + ("" if all(flags.values()) else "（未達：停下調查並回報，不自動判定失敗）"))
    print(f"已寫出 {cfg.path('verify', 'dir') / 'pyserini_compare.csv'}")
    return 0


def _run_sanity(cfg: Any, args: argparse.Namespace) -> int:
    names = ("fixture", "wands") if args.query_set == "all" else (args.query_set,)
    n_fail = 0
    for name in names:
        try:
            rows, checks = sanity(cfg, name)
        except SanityError as exc:
            print(f"== {name} ==\n  [FAIL] 無法進行健全性檢查：{exc}")
            n_fail += 1
            continue
        write_sanity_csv(cfg.path("verify", "dir") / "sanity.csv", rows)
        print(f"== {name} ==")
        table: dict[str, dict[str, Any]] = {}
        for _, run_name, metric, value in rows:
            table.setdefault(run_name, {})[metric] = value
        for run_name in ("ours", "pyserini", "oracle", "random"):
            if run_name in table and "ndcg@10" in table[run_name]:
                m = table[run_name]
                print(f"  {run_name:8} nDCG@10 {m['ndcg@10']:.4f}  Recall@100 {m['recall@100']:.4f}  "
                      f"MAP {m['map']:.4f}  judged@10 {m['judged@10']:.4f}")
        for status, check, detail in checks:
            print(f"  [{status}] {check}：{detail}")
        n_fail += sum(1 for c in checks if c[0] == FAIL)
    print(f"已寫出 {cfg.path('verify', 'dir') / 'sanity.csv'}；{n_fail} 個 FAIL")
    return 1 if n_fail else 0

