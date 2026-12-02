"""評估子指令（`main.py eval`，B4，規格 3.5）。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from langchain_core.documents import Document

from rag.config import (
    HW3_ROOT,
    BuildNotDoneError,
    ConfigError,
    get_config,
    paths,
    require_build_done,
)
from rag.prompt import build_plain_chain, build_rag_chain
from rag.retrieve import retrieve
from rag.vectorstore import EmbedMismatchError

HELP = "對 eval/testset.jsonl 執行檢索評估與無 RAG / Hybrid RAG 生成對照"
TESTSET_PATH = HW3_ROOT / "eval" / "testset.jsonl"
_REQUIRED_KEYS = ("id", "type", "query", "gold_docids", "answer", "paraphrase")
_MODES = ("lexical", "semantic", "hybrid")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """註冊 `eval` 子指令參數。"""
    parser.add_argument(
        "--skip-llm",
        action="store_true",
        help="只產出 retrieval_eval.md，略過 compare.md 的 LLM 生成",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="停用 process 內 LLM 實例快取",
    )


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def load_testset(path: Path, limit: int | None = None) -> tuple[list[dict[str, Any]], int]:
    """讀取並驗證 testset.jsonl；若 limit 不為 None 則過濾 gold_docids < limit。"""
    if not path.is_file():
        raise FileNotFoundError(f"找不到測試集檔案：{path}")
    items: list[dict[str, Any]] = []
    skipped = 0
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            raise ValueError(f"testset.jsonl 第 {lineno} 行 JSON 格式錯誤：{e}") from e
        if not isinstance(obj, dict) or any(k not in obj for k in _REQUIRED_KEYS):
            raise ValueError(f"testset.jsonl 第 {lineno} 行缺少必要欄位（需含 {', '.join(_REQUIRED_KEYS)}）")
        golds = [int(d) for d in obj["gold_docids"]]
        if limit is not None:
            golds = [d for d in golds if d < limit]
            if not golds:
                skipped += 1
                continue
        obj = {**obj, "gold_docids": golds}
        items.append(obj)
    if not items and skipped == 0:
        raise ValueError(f"測試集為空：{path}")
    return items, skipped


def _score_query(ranked_docids: list[int], gold: set[int]) -> tuple[float, float, float]:
    top5 = ranked_docids[:5]
    hit1 = 1.0 if top5 and top5[0] in gold else 0.0
    hit5 = 1.0 if any(d in gold for d in top5) else 0.0
    rr = next((1.0 / i for i, d in enumerate(top5, 1) if d in gold), 0.0)
    return hit1, hit5, rr


def _group_filter(items: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    return [
        ("all", items),
        ("fact", [x for x in items if x["type"] == "fact"]),
        ("fact (paraphrase)", [x for x in items if x["type"] == "fact" and x["paraphrase"]]),
        ("fact (non-paraphrase)", [x for x in items if x["type"] == "fact" and not x["paraphrase"]]),
        ("token", [x for x in items if x["type"] == "token"]),
    ]


def _evaluate_retrieval(
    items: list[dict[str, Any]],
    *,
    k_each: int,
    k_final: int,
    tau: float,
) -> tuple[str, list[dict[str, Any]], dict[str, list[Document]]]:
    per_mode_scores: dict[str, dict[str, tuple[float, float, float]]] = {m: {} for m in _MODES}
    threshold_rows: list[dict[str, Any]] = []
    hybrid_cache: dict[str, list[Document]] = {}

    for item in items:
        qid, query = str(item["id"]), str(item["query"])
        gold = set(item["gold_docids"])

        lex_docs = retrieve(query, k=k_each, mode="lexical")
        sem_docs = retrieve(query, k=k_each, mode="semantic")
        hyb_docs = retrieve(query, k=max(5, k_final), mode="hybrid")
        hybrid_cache[qid] = hyb_docs[:k_final]

        for mode_name, docs in (("lexical", lex_docs), ("semantic", sem_docs), ("hybrid", hyb_docs)):
            ranked_ids = [int(d.metadata["docid"]) for d in docs]
            per_mode_scores[mode_name][qid] = _score_query(ranked_ids, gold)

        lex_ids = {int(d.metadata["docid"]) for d in lex_docs}
        for d in sem_docs:
            docid = int(d.metadata["docid"])
            if docid in gold and docid not in lex_ids:
                score = float(d.metadata["score"])
                threshold_rows.append({
                    "qid": qid,
                    "docid": docid,
                    "trec_id": str(d.metadata.get("trec_id") or ""),
                    "score": score,
                    "ok": score >= tau,
                })

    lines = [
        "# Retrieval Evaluation",
        "",
        f"- 題數：{len(items)}（`k_each={k_each}`, `k_final={k_final}`, `semantic_min_score={tau:.2f}`）",
        "",
        "| 分組 | 題數 | 模式 | Hit@1 | Hit@5 | MRR |",
        "|---|---:|---|---:|---:|---:|",
    ]
    for gname, gitems in _group_filter(items):
        if not gitems:
            continue
        for mode_name in _MODES:
            vals = [per_mode_scores[mode_name][str(x["id"])] for x in gitems]
            n = len(vals)
            h1 = sum(v[0] for v in vals) / n
            h5 = sum(v[1] for v in vals) / n
            mrr = sum(v[2] for v in vals) / n
            lines.append(f"| {gname} | {n} | {mode_name} | {h1:.3f} | {h5:.3f} | {mrr:.3f} |")

    lines.extend([
        "",
        f"## 語意門檻檢查（只出現在 semantic 前 {k_each}、不在 lexical 前 {k_each} 的 gold；門檻 `{tau:.2f}`）",
        "",
    ])
    if not threshold_rows:
        lines.append("（無符合條件的語意獨有 gold 文件）")
    else:
        lines.extend([
            "| 題號 | docid | trec_id | semantic score | 狀態 |",
            "|---|---:|---|---:|---|",
        ])
        for row in threshold_rows:
            status = f"✅ >= {tau:.2f}" if row["ok"] else f"⚠️ < {tau:.2f}（建議調降）"
            lines.append(
                f"| {row['qid']} | {row['docid']} | {row['trec_id']} | {row['score']:.4f} | {status} |"
            )

    return "\n".join(lines) + "\n", threshold_rows, hybrid_cache


def _evaluate_compare(
    items: list[dict[str, Any]],
    hybrid_cache: dict[str, list[Document]],
    *,
    use_cache: bool,
) -> str:
    plain_chain = build_plain_chain(use_cache=use_cache)
    rag_chain = build_rag_chain(use_cache=use_cache)

    lines = [
        "# Generation Comparison (None vs Hybrid RAG)",
        "",
        f"- 題數：{len(items)}",
        "",
    ]
    for item in items:
        qid = str(item["id"])
        query = str(item["query"])
        docs = hybrid_cache[qid]
        plain_ans = plain_chain.invoke({"question": query})
        rag_ans = rag_chain.invoke({"question": query, "docs": docs})

        lines.extend([
            f"## {qid} ({item['type']}; paraphrase={str(bool(item['paraphrase'])).lower()})",
            "",
            f"- **Query**：{query}",
            f"- **Gold Answer**：{item['answer']}",
            f"- **Gold docids**：{item['gold_docids']}",
            "",
            "### 無 RAG（mode: none）",
            plain_ans,
            "",
            "### Hybrid RAG（mode: hybrid）",
            rag_ans,
            "",
            "**References**：",
        ])
        if not docs:
            lines.append("- （無檢索結果）")
        else:
            for i, d in enumerate(docs, 1):
                m = d.metadata
                src = "+".join(m.get("sources") or [])
                lines.append(
                    f"{i}. `{m.get('trec_id')}` | {m.get('url') or ''} | sources: {src} | score: {float(m.get('score', 0.0)):.6f}"
                )
        lines.extend(["", "---", ""])
    return "\n".join(lines)


def run(args: argparse.Namespace) -> int:
    """執行 `eval` 子指令並回傳 exit code。"""
    use_cache = not bool(args.no_cache)
    try:
        cfg = get_config()
        p = paths(bool(cfg["runtime"]["use_fixtures"]), cfg)
        meta = require_build_done(p["build_meta"])
        limit = meta.get("limit")
        items, skipped = load_testset(TESTSET_PATH, limit=int(limit) if limit is not None else None)
        if skipped:
            print(f"[eval] fixtures 模式（limit={limit}）略過 {skipped} 題無有效 gold 之題目", file=sys.stderr)

        ret_cfg = cfg["retrieval"]
        k_each = int(ret_cfg["k_each"])
        k_final = int(ret_cfg["k_final"])
        tau = float(ret_cfg["semantic_min_score"])

        t0 = time.perf_counter()
        ret_md, threshold_rows, hybrid_cache = _evaluate_retrieval(
            items, k_each=k_each, k_final=k_final, tau=tau
        )
        out_dir = p["output_dir"]
        ret_path = out_dir / "retrieval_eval.md"
        _atomic_write(ret_path, ret_md)
        print(f"[eval] 已寫入 {ret_path}（{time.perf_counter() - t0:.2f}s）", file=sys.stderr)

        low_rows = [r for r in threshold_rows if not r["ok"]]
        if low_rows:
            print(
                f"[eval] 警告：共有 {len(low_rows)} 筆語意獨有 gold 分數低於 semantic_min_score={tau:.2f}，建議調降門檻。",
                file=sys.stderr,
            )

        if not args.skip_llm:
            t1 = time.perf_counter()
            cmp_md = _evaluate_compare(items, hybrid_cache, use_cache=use_cache)
            cmp_path = out_dir / "compare.md"
            _atomic_write(cmp_path, cmp_md)
            print(f"[eval] 已寫入 {cmp_path}（{time.perf_counter() - t1:.2f}s）", file=sys.stderr)
        else:
            print("[eval] 已指定 --skip-llm，略過 compare.md", file=sys.stderr)

        return 0
    except (ConfigError, BuildNotDoneError, EmbedMismatchError) as e:
        print(f"前置檢查失敗：{e}", file=sys.stderr)
        return 1
    except (FileNotFoundError, ValueError) as e:
        print(f"執行錯誤：{e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(
            f"評估失敗：系統或資料狀態異常（{type(e).__name__}），請確認設定與產物後重試。",
            file=sys.stderr,
        )
        return 1
