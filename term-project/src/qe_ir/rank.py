"""排序模型：VSM、BM25、BM25F-a、BM25F-b、search、search_text、explain（CONTRACTS §6）。負責人：A。

T02-03（plans/T02-ranking.md §3）：正式引擎 `RankEngine`。

- 包住 `qe_ir.index.Index`（doc_vector、collection_stats 直接委派）；計分參數 k1、b、欄位權重在建立引擎時
  由 config `[rank]` 傳入，不存在索引中。
- **impact 陣列**：每個 model 第一次使用時算一次 `impact[p] = term_score(t, d)`，與 contents 的 postings
  逐筆對齊（p 為 contents postings 的位置）。查詢時 `scores[post_doc] += w_t · impact`（numpy），
  所以 `score(d) = Σ_t w_t · term_score(t, d)`（§5 線性計分）。公式與 stub 相同（運算順序也相同）。
- idf：BM25 類 ln(1 + (N − df + 0.5)/(df + 0.5))，df、N 取自 contents（D-13）。
- 排序：分數 > 0 的文件中，先以 numpy 取出所有可能進入前 k 名的候選（含與第 k 名同分者），
  再交給 `api.rank`，保證同分規則與 stub、run 檔一致。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

import numpy as np

from qe_ir import api
from qe_ir.index import Index

IMPLEMENTED_MODELS = ("bm25",)  # T02-04 加入 vsm、bm25f_a、bm25f_b


class RankEngine:
    """CONTRACTS §5 的正式引擎（`api.open_engine("index")`）。"""

    def __init__(self, index: Index, k1: float, b: float, field_weights: Mapping[str, float]) -> None:
        missing = set(api.FIELDS) - set(field_weights)
        if missing:
            raise ValueError(f"field_weights 缺少欄位：{sorted(missing)}")
        self.index = index
        self.k1 = float(k1)
        self.b = float(b)
        self.field_weights = {f: float(field_weights[f]) for f in api.FIELDS}
        self.analyzer_ver = index.analyzer_ver
        self._contents = index.fields["contents"]
        self._docids = index.docids()
        self._impacts: dict[str, np.ndarray] = {}
        self._bm25_doc_len: np.ndarray | None = None  # 只供 verify 的診斷（with_bm25_doc_len）

    # ---------- 委派給索引 ----------

    def docids(self) -> list[str]:
        return self.index.docids()

    def doc_vector(self, docid: str, field: str = "contents") -> dict[str, int]:
        return self.index.doc_vector(docid, field)

    def collection_stats(self, field: str = "contents") -> api.CollectionStats:
        return self.index.collection_stats(field)

    # ---------- impact ----------

    def _idf_bm25(self) -> np.ndarray:
        """每個 term id 的 BM25 idf（df 取自 contents）；長度 = 詞彙量。"""
        n = float(self.index.num_docs)
        df = self._contents.df.astype(np.float64)
        return np.log(1 + (n - df + 0.5) / (df + 0.5))

    def _postings_term(self) -> np.ndarray:
        """contents postings 每一筆所屬的 term id。"""
        return np.repeat(np.arange(len(self._contents.df)), self._contents.df)

    def _impact_bm25(self) -> np.ndarray:
        """CONTRACTS §6 `bm25`：idf(t) · tf·(k1+1) / (tf + k1·(1 − b + b·len/avglen))，在 contents 上。"""
        c = self._contents
        tf = c.post_tf.astype(np.float64)
        doc_len = c.doc_len if self._bm25_doc_len is None else self._bm25_doc_len
        length = doc_len[c.post_doc].astype(np.float64)
        avglen = self.collection_stats("contents").avg_len
        norm = 1 - self.b + self.b * length / avglen
        idf = self._idf_bm25()[self._postings_term()]
        return idf * tf * (self.k1 + 1) / (tf + self.k1 * norm)

    def with_bm25_doc_len(self, doc_len: np.ndarray) -> "RankEngine":
        """回傳另一個引擎：bm25 的長度正規化改用 doc_len（avglen 仍用正確值）。

        只供 T02-06 的診斷：代入 Lucene 有損編碼後的文件長度，確認與 Pyserini 的差異來源。
        """
        other = RankEngine(self.index, self.k1, self.b, self.field_weights)
        other._bm25_doc_len = np.asarray(doc_len)
        return other

    def impact(self, model: str) -> np.ndarray:
        """model 的 impact 陣列（與 contents postings 對齊）；第一次呼叫時計算並快取。"""
        api.validate_model(model)
        if model not in self._impacts:
            if model not in IMPLEMENTED_MODELS:
                raise NotImplementedError(f"model {model!r} 尚未實作（T02-04）")
            self._impacts[model] = getattr(self, f"_impact_{model}")()
        return self._impacts[model]

    # ---------- CONTRACTS §5 ----------

    def scores(self, query: Mapping[str, float], model: str) -> np.ndarray:
        """每篇文件的分數（長度 N，依索引內部順序）；query 須已通過 `api.validate_query`。"""
        impact = self.impact(model)
        c = self._contents
        out = np.zeros(self.index.num_docs, dtype=np.float64)
        for term, weight in query.items():
            tid = self.index.term_id.get(term)
            if tid is None:
                continue
            lo, hi = c.term_ptr[tid], c.term_ptr[tid + 1]
            out[c.post_doc[lo:hi]] += weight * impact[lo:hi]  # 同一詞內 doc 不重複，可直接以索引相加
        return out

    def search(self, query: Mapping[str, float], model: str, k: int = 1000) -> list[tuple[str, float]]:
        """加權 query 檢索（§5）：分數 > 0 的文件依 §5 排序，最多 k 筆。"""
        api.validate_model(model)
        api.validate_k(k)
        q = api.validate_query(query)
        scores = self.scores(q, model)
        cand = np.flatnonzero(scores > 0)
        if len(cand) > k:
            # 第 k 大的分數 v；四捨五入到 SCORE_DECIMALS 位後可能與 v 同分的文件，原始分數必 > v − 1e-6
            v = np.partition(scores[cand], len(cand) - k)[len(cand) - k]
            cand = cand[scores[cand] > v - 10.0 ** -api.SCORE_DECIMALS]
        return api.rank([(self._docids[i], float(scores[i])) for i in cand.tolist()], k)

    def search_text(self, text: str, model: str, k: int = 1000) -> list[tuple[str, float]]:
        """analyze(text) 的原始 tf 當權重（§5）。T02-05 一併以契約測試驗收。"""
        return self.search(dict(Counter(api.analyze(text))), model, k)


def open_index_engine(corpus_path: Any = None, cfg: Any = None) -> RankEngine:
    """`api.open_engine("index")` 的實作：corpus_path 為 None 時載入磁碟索引，否則在記憶體中建索引。"""
    from qe_ir.analyze import analyzer_from_config
    from qe_ir.config import get_config
    from qe_ir.index import build_from_corpus, default_index_dir

    cfg = cfg if cfg is not None else get_config()
    if corpus_path is None:
        version = analyzer_from_config(cfg).version
        index = Index.load(default_index_dir(cfg, version), expect_analyzer_ver=version)
    else:
        index = build_from_corpus(corpus_path, cfg)
    return RankEngine(index, cfg.get("rank", "k1"), cfg.get("rank", "b"), cfg.get("rank", "field_weights"))
