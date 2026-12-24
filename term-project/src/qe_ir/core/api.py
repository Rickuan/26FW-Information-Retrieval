"""CONTRACTS §5 加權 query 介面的唯一入口（T00-03；正式引擎於 T02-05 接上）。

使用方式（詳見 docs/specs/API.md）：

    from qe_ir.core import api
    terms = api.analyze("Red Sofa")               # ['red', 'sofa']
    engine = api.open_engine("stub")              # fixture 上的 stub 引擎
    engine.search({"red": 0.5, "sofa": 0.5}, "bm25", k=10)

- `analyze()` 與 `analyzer_ver()` 是全系統唯一的文字處理；委派給 `qe_ir.engine.analyze`（T02-01，D-10），
  設定取自 config `[analyze]`。
- 引擎物件提供 search、search_text、doc_vector、collection_stats、explain（`Engine` protocol）。
- 排序規則（§5）：分數四捨五入到 `SCORE_DECIMALS` 位後降冪，同分時 docid（字串）升冪。
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

# CONTRACTS §4、§6 的 model 名稱
MODELS: tuple[str, ...] = ("vsm", "bm25", "bm25f_a", "bm25f_b")
# CONTRACTS §2 corpus 的分欄位欄位（contents 依此順序以換行串接）
FIELDS: tuple[str, ...] = ("name", "class", "category", "description", "features")
ALL_FIELDS: tuple[str, ...] = FIELDS + ("contents",)
# 排序與 run 檔共用的分數精度：分數在此精度下相等即視為「同分」（§5），run 檔也以此位數寫出（T00-04）
SCORE_DECIMALS = 6


# ---------- 回傳型別 ----------

@dataclass(frozen=True)
class CollectionStats:
    """`collection_stats(field)` 的回傳值（CONTRACTS §5）。"""

    field: str
    num_docs: int                 # N
    df: Mapping[str, int]         # term → 含該詞的文件數
    cf: Mapping[str, int]         # term → 全部文件中的出現次數
    total_terms: int              # 該欄位的總詞數（= Σ cf）
    avg_len: float                # 平均長度（= total_terms / N；N 含該欄位為空的文件）

    def lm(self, term: str) -> float:
        """collection language model：P(term | C) = cf / total_terms；未出現的詞為 0。"""
        if self.total_terms == 0:
            return 0.0
        return self.cf.get(term, 0) / self.total_terms


@dataclass(frozen=True)
class ExplanationItem:
    """一個 (詞, 欄位) 對分數的貢獻；contribution = query_weight × 該欄位分到的 term_score。"""

    term: str
    field: str
    query_weight: float
    contribution: float
    details: Mapping[str, float] = field(default_factory=dict)  # tf、df、idf、len、avglen 等


@dataclass(frozen=True)
class Explanation:
    """`explain(query, docid, model)` 的回傳值；items 的 contribution 加總 = score。"""

    docid: str
    model: str
    score: float
    items: tuple[ExplanationItem, ...]

    def total(self) -> float:
        return sum(item.contribution for item in self.items)


class Engine(Protocol):
    """CONTRACTS §5 的引擎介面；stub 與正式引擎都實作這組方法。"""

    analyzer_ver: str

    def search(self, query: Mapping[str, float], model: str, k: int = 1000) -> list[tuple[str, float]]: ...
    def search_text(self, text: str, model: str, k: int = 1000) -> list[tuple[str, float]]: ...
    def doc_vector(self, docid: str, field: str = "contents") -> dict[str, int]: ...
    def collection_stats(self, field: str = "contents") -> CollectionStats: ...
    def explain(self, query: Mapping[str, float], docid: str, model: str) -> Explanation: ...
    def docids(self) -> list[str]: ...
    def doc(self, docid: str) -> dict[str, str]: ...


# ---------- 全系統唯一文字處理 ----------

def analyze(text: str) -> list[str]:
    """全系統唯一的斷詞（§5）；規則見 `qe_ir.engine.analyze`（D-10）。"""
    from qe_ir.engine import analyze as _analyze  # 延遲匯入：只在需要時載入 nltk

    return _analyze.analyze(text)


def analyzer_ver() -> str:
    """目前 analyze() 設定的 hash（§5）；擴展檔與索引以此判斷是否失效（§3）。"""
    from qe_ir.engine import analyze as _analyze

    return _analyze.analyzer_ver()


# ---------- 共用規則（stub 與正式引擎都呼叫） ----------

def sort_key(item: tuple[str, float]) -> tuple[float, str]:
    """§5 排序：分數（四捨五入到 SCORE_DECIMALS 位）降冪，同分 docid 升冪（字串比較）。"""
    docid, score = item
    return (-round(score, SCORE_DECIMALS), docid)


def rank(scores: Mapping[str, float] | Iterable[tuple[str, float]], k: int) -> list[tuple[str, float]]:
    """依 sort_key 排序並截斷為前 k 筆；回傳的分數保留原始精度。"""
    items = list(scores.items()) if isinstance(scores, Mapping) else list(scores)
    return sorted(items, key=sort_key)[:k]


def validate_query(query: Mapping[str, float]) -> dict[str, float]:
    """檢查加權 query：key 為非空字串，權重為有限、非負的數字；回傳去掉權重 0 的副本。"""
    if not isinstance(query, Mapping):
        raise TypeError(f"query 必須是 dict[str, float]，實際為 {type(query).__name__}")
    out: dict[str, float] = {}
    for term, weight in query.items():
        if not isinstance(term, str) or not term:
            raise ValueError(f"query 的詞必須是非空字串：{term!r}")
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise ValueError(f"詞 {term!r} 的權重必須是數字：{weight!r}")
        if not math.isfinite(weight) or weight < 0:
            raise ValueError(f"詞 {term!r} 的權重必須是有限的非負數：{weight!r}")
        if weight > 0:
            out[term] = float(weight)
    return out


def doc_fields(record: Mapping[str, Any]) -> dict[str, str]:
    """corpus 紀錄 → `doc()` 的回傳格式：`id` 與五個欄位的原文（新 dict，不含 contents，缺值為空字串）。"""
    return {"id": str(record["id"]), **{f: str(record.get(f) or "") for f in FIELDS}}


def validate_model(model: str) -> None:
    if model not in MODELS:
        raise ValueError(f"未知的 model {model!r}；可用：{', '.join(MODELS)}")


def validate_k(k: int) -> None:
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError(f"k 必須是 ≥ 1 的整數：{k!r}")


def validate_field(name: str) -> None:
    if name not in ALL_FIELDS:
        raise ValueError(f"未知的欄位 {name!r}；可用：{', '.join(ALL_FIELDS)}")


# ---------- 取得引擎 ----------

def open_engine(kind: str = "stub", corpus_path: Path | str | None = None, cfg: Any = None) -> Engine:
    """建立引擎。

    Args:
        kind: "stub"（fixture 上的暴力法參考實作）或 "index"（正式引擎 `qe_ir.engine.rank.RankEngine`，D-33）。
        corpus_path: corpus.jsonl。stub：None 時用 fixture（`<fixtures_dir>/processed/corpus.jsonl`）。
            index：None 時載入磁碟索引 `[index] dir/{dataset}/{analyzer_ver}/`；有給時在記憶體中建索引。
        cfg: `qe_ir.core.config.Config`；None 時讀 config.toml（k1、b、欄位權重取自 [rank]）。
    """
    from qe_ir.core.config import get_config

    cfg = cfg if cfg is not None else get_config()
    if kind == "index":
        from qe_ir.engine.rank import open_index_engine

        return open_index_engine(corpus_path, cfg)
    if corpus_path is None:
        corpus_path = cfg.path("paths", "fixtures_dir") / "processed" / "corpus.jsonl"
    if kind == "stub":
        from qe_ir.engine.stub import StubEngine

        return StubEngine.from_jsonl(
            corpus_path,
            k1=cfg.get("rank", "k1"),
            b=cfg.get("rank", "b"),
            field_weights=cfg.get("rank", "field_weights"),
        )
    raise ValueError(f"未知的引擎種類 {kind!r}；可用：'stub'、'index'")
