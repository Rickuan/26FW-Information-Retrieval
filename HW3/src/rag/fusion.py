"""RRF 合併詞彙、語意兩路的檢索結果（規格 2.7，A5）。

- 以 docid 為單位合併：`score(d) = Σ 1 / (rrf_k + rank_i(d))`，rank_i 取該路清單的位置（1 起算），
  不使用上游的 metadata["rank"]。排序以 `fractions.Fraction` 精確比較，metadata["score"] 存 float。
- 同分規則（A5 決定 (a)）：兩路都有 > 只有詞彙 > 只有語意；仍同分時依 docid 遞增。
- 語意門檻（A5 決定 (d)）：只出現在語意那一路、且語意分數低於 `semantic_min_score` 的文件不納入；
  兩路都有的文件不受門檻影響。語意那一路的名次不因過濾而改變。
- passage：兩路都有時用語意那一路的 pid 與內容，否則用該路的。
- 每一路第 1 名保證（A6）：`guarantee_k`（≥ 3 才套用）時，詞彙那一路第 1 名與語意那一路過濾後的最高名次文件
  若不在前 guarantee_k，取代前 guarantee_k 中名次最低的非保證文件；前 guarantee_k 與其後各自依原合併順序排列。
  名次由合併規則決定，score 為原始 RRF 分數，因此相鄰名次的分數可能不是遞減。
- 只依賴 langchain_core：不匯入 lexical / semantic / hwlib / faiss（組裝放在 retrieve.py）。
"""
from __future__ import annotations

from fractions import Fraction
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from rag.config import get_config

LEXICAL, SEMANTIC = "lexical", "semantic"

# 同分時的類別順序（數字小者在前）
_BOTH, _LEXICAL_ONLY, _SEMANTIC_ONLY = 0, 1, 2

# 每一路第 1 名保證只在 k ≥ 3 時套用（A6 Q3）：k = 2 時會擠掉代表兩路共識的合併第 1 名
GUARANTEE_MIN_K = 3


def _positions(docs: list[Document], name: str) -> dict[int, tuple[int, Document]]:
    """docid → (清單位置 1 起算, Document)；同一清單 docid 重複時 raise ValueError。"""
    out: dict[int, tuple[int, Document]] = {}
    for i, d in enumerate(docs, 1):
        docid = int(d.metadata["docid"])
        if docid in out:
            raise ValueError(f"{name} 那一路的結果中 docid {docid} 重複（應先依 docid 去重）")
        out[docid] = (i, d)
    return out


def _guarantee_top1(order: list[int], lexical: list[Document], semantic: list[Document],
                    k: int) -> list[int]:
    """依 A6 規則調整合併後的 docid 順序：讓兩路的第 1 名（語意那一路取過濾後的最高名次）進入前 k。"""
    if k < GUARANTEE_MIN_K or len(order) <= k:
        return order
    kept = set(order)
    must: list[int] = []
    if lexical:
        must.append(int(lexical[0].metadata["docid"]))     # 詞彙那一路不受門檻影響，一定在合併結果中
    s1 = next((int(d.metadata["docid"]) for d in semantic if int(d.metadata["docid"]) in kept), None)
    if s1 is not None and s1 not in must:
        must.append(s1)
    top = order[:k]
    for m in must:
        if m not in top:
            victim = next(d for d in reversed(top) if d not in must)
            top.remove(victim)
            top.append(m)
    chosen = set(top)
    return [d for d in order if d in chosen] + [d for d in order if d not in chosen]


def rrf_fuse(lexical: list[Document], semantic: list[Document], *, rrf_k: int,
             semantic_min_score: float | None = None,
             guarantee_k: int | None = None) -> list[Document]:
    """合併兩路結果，回傳依 RRF 排序的全部文件（rank 為 1..n，每個 docid 一筆）。

    Args:
        lexical, semantic: 各自依 rank 排序、docid 不重複的檢索結果（metadata 依規格 1.4）。
        rrf_k: RRF 常數（config 的 rrf_k），必須是 ≥ 0 的整數。
        semantic_min_score: 只出現在語意那一路的文件，語意 metadata["score"] 低於此值就不納入；
            None 表示不過濾。
        guarantee_k: 每一路第 1 名保證進入的前幾名（A6）；None 表示不保證，小於 3 時不套用。

    Raises:
        ValueError: rrf_k 或 guarantee_k 不合法，或同一路中 docid 重複。
    """
    if isinstance(rrf_k, bool) or not isinstance(rrf_k, int) or rrf_k < 0:
        raise ValueError(f"rrf_k 必須是 ≥ 0 的整數，實際為 {rrf_k!r}")
    if guarantee_k is not None and (isinstance(guarantee_k, bool) or not isinstance(guarantee_k, int)
                                    or guarantee_k < 1):
        raise ValueError(f"guarantee_k 必須是 ≥ 1 的整數或 None，實際為 {guarantee_k!r}")
    lex = _positions(lexical, LEXICAL)
    sem = _positions(semantic, SEMANTIC)

    ranked: list[tuple[tuple[Fraction, int, int], Document, Fraction, list[str]]] = []
    for docid in lex.keys() | sem.keys():
        in_lex, in_sem = docid in lex, docid in sem
        if (not in_lex and semantic_min_score is not None
                and float(sem[docid][1].metadata["score"]) < semantic_min_score):
            continue
        score = Fraction(0)
        if in_lex:
            score += Fraction(1, rrf_k + lex[docid][0])
        if in_sem:
            score += Fraction(1, rrf_k + sem[docid][0])
        category = _BOTH if in_lex and in_sem else (_LEXICAL_ONLY if in_lex else _SEMANTIC_ONLY)
        sources = [name for name, hit in ((LEXICAL, in_lex), (SEMANTIC, in_sem)) if hit]
        base = sem[docid][1] if in_sem else lex[docid][1]
        ranked.append(((-score, category, docid), base, score, sources))

    ranked.sort(key=lambda item: item[0])
    if guarantee_k is not None:
        by_docid = {item[0][2]: item for item in ranked}
        order = _guarantee_top1([item[0][2] for item in ranked], lexical, semantic, guarantee_k)
        ranked = [by_docid[d] for d in order]
    out: list[Document] = []
    for rank, (key, base, score, sources) in enumerate(ranked, 1):
        m = base.metadata
        out.append(Document(page_content=base.page_content, metadata={
            "docid": key[2],
            "trec_id": m["trec_id"],
            "url": m["url"],
            "pid": int(m["pid"]),
            "score": float(score),
            "rank": rank,
            "sources": sources,
        }))
    return out


class HybridRetriever(BaseRetriever):
    """兩路各 invoke 一次後以 rrf_fuse 合併；回傳全部合併結果（截斷交給 retrieve）。

    guarantee_k 為 None 表示不套用每一路第 1 名保證；retrieve() 會依每次的 k 覆寫此欄位（A6 Q2）。
    """

    lexical: BaseRetriever
    semantic: BaseRetriever
    rrf_k: int
    semantic_min_score: float | None = None
    guarantee_k: int | None = None

    @classmethod
    def from_config(cls, lexical: BaseRetriever, semantic: BaseRetriever,
                    cfg: dict[str, Any] | None = None) -> HybridRetriever:
        r = (cfg or get_config())["retrieval"]
        guarantee = r.get("guarantee_top1", False)     # 缺少此鍵時不保證（相容 A6 之前的設定）
        if not isinstance(guarantee, bool):
            raise ValueError(f"[retrieval].guarantee_top1 必須是 true / false，實際為 {guarantee!r}")
        return cls(lexical=lexical, semantic=semantic, rrf_k=int(r["rrf_k"]),
                   semantic_min_score=float(r["semantic_min_score"]),
                   guarantee_k=int(r["k_final"]) if guarantee else None)

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun | None = None,
    ) -> list[Document]:
        config = {"callbacks": run_manager.get_child()} if run_manager else None
        lexical = self.lexical.invoke(query, config=config)
        semantic = self.semantic.invoke(query, config=config)
        return rrf_fuse(lexical, semantic, rrf_k=self.rrf_k,
                        semantic_min_score=self.semantic_min_score, guarantee_k=self.guarantee_k)
