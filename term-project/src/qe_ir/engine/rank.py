"""排序模型：VSM、BM25、BM25F-a、BM25F-b、search、search_text、explain（CONTRACTS §6）。負責人：A。

T02-03（plans/T02-ranking.md §3）：正式引擎 `RankEngine`。

- 包住 `qe_ir.engine.index.Index`（doc_vector、collection_stats 直接委派）；計分參數 k1、b、欄位權重在建立引擎時
  由 config `[rank]` 傳入，不存在索引中。
- **impact 陣列**：每個 model 第一次使用時算一次 `impact[p] = term_score(t, d)`，與 contents 的 postings
  逐筆對齊（p 為 contents postings 的位置）。查詢時 `scores[post_doc] += w_t · impact`（numpy），
  所以 `score(d) = Σ_t w_t · term_score(t, d)`（§5 線性計分）。公式與 stub 相同（運算順序也相同）。
- idf：BM25 類 ln(1 + (N − df + 0.5)/(df + 0.5))，df、N 取自 contents（D-13）。
- 欄位模型（bm25f_a、bm25f_b）：各欄位的 postings 依 (詞, 文件) 對齊到 contents postings 後累加。
- `explain`（T02-05）：不走 impact 陣列，以純 Python 依同一組公式逐 (詞, 欄位) 重算（與 stub 相同的順序），
  因此「各項加總 = search 分數」是兩條獨立計算路徑的交叉檢查。
- 排序：分數 > 0 的文件中，先以 numpy 取出所有可能進入前 k 名的候選（含與第 k 名同分者），
  再交給 `api.rank`，保證同分規則與 stub、run 檔一致。
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from qe_ir.core import api
from qe_ir.engine.index import Index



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
        self._docs: dict[str, dict[str, str]] | None = None  # doc() 第一次呼叫時載入

    # ---------- 委派給索引 ----------

    def docids(self) -> list[str]:
        return self.index.docids()

    def doc_vector(self, docid: str, field: str = "contents") -> dict[str, int]:
        return self.index.doc_vector(docid, field)

    def collection_stats(self, field: str = "contents") -> api.CollectionStats:
        return self.index.collection_stats(field)

    # ---------- 顯示用原始欄位 ----------

    def doc(self, docid: str) -> dict[str, str]:
        """商品的原始欄位（僅供顯示，API.md `doc`）；第一次呼叫時讀入索引 meta 記錄的 corpus。"""
        if self._docs is None:
            self._docs = self._load_docs()
        if docid not in self._docs:
            raise KeyError(f"未知的 docid：{docid}")
        return dict(self._docs[docid])

    def _load_docs(self) -> dict[str, dict[str, str]]:
        """讀 `meta.corpus.path`，比對 sha256 與 docid 集合；不一致代表 corpus 在建索引後被改過。"""
        from qe_ir.experiments.runs import file_sha256

        info = self.index.meta.get("corpus") or {}
        path = Path(info["path"]) if info.get("path") else None
        if path is None or not path.is_file():
            raise RuntimeError(f"索引沒有可用的 corpus 紀錄（{path}）；請重新執行 index build")
        if file_sha256(path) != info.get("sha256"):
            raise RuntimeError(f"corpus 與建索引時不同（sha256 不符）：{path}；請重新執行 index build")
        with path.open(encoding="utf-8") as fh:
            docs = {str(r["id"]): api.doc_fields(r) for r in (json.loads(line) for line in fh if line.strip())}
        if sorted(docs) != sorted(self.index.docids()):
            raise RuntimeError(f"corpus 的 docid 與索引不同：{path}；請重新執行 index build")
        return docs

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

    def _idf_vsm(self) -> np.ndarray:
        """VSM 的 idf = log10(N / df)（df 取自 contents，D-13）；df = 0 的詞為 0（不會出現在 postings）。"""
        n = float(self.index.num_docs)
        df = self._contents.df.astype(np.float64)
        with np.errstate(divide="ignore"):
            return np.where(df > 0, np.log10(n / np.maximum(df, 1)), 0.0)

    def _impact_vsm(self) -> np.ndarray:
        """CONTRACTS §6 `vsm` + D-13：idf(t) · (1 + log10 tf) · idf(t) / ‖d‖。

        ‖d‖ = sqrt(Σ_t ((1 + log10 tf) · idf(t))²) 在 contents 上；‖d‖ = 0 的文件（全部詞的 idf 為 0）分數為 0。
        """
        c = self._contents
        idf = self._idf_vsm()[self._postings_term()]
        w = (1 + np.log10(c.post_tf.astype(np.float64))) * idf  # 文件端 lt 權重
        norm = np.sqrt(np.bincount(c.post_doc, weights=w * w, minlength=self.index.num_docs))
        d_norm = norm[c.post_doc]
        out = np.zeros(len(w))
        ok = d_norm > 0
        out[ok] = idf[ok] * (1 + np.log10(c.post_tf[ok].astype(np.float64))) * idf[ok] / d_norm[ok]
        return out

    def _field_positions(self, field: str) -> np.ndarray:
        """欄位 postings 的每一筆在 contents postings 中的位置（同一 (詞, 文件)）。"""
        c, fi = self._contents, self.index.fields[field]
        n = np.int64(self.index.num_docs)
        c_key = self._postings_term().astype(np.int64) * n + c.post_doc
        f_key = np.repeat(np.arange(len(fi.df), dtype=np.int64), fi.df) * n + fi.post_doc
        pos = np.searchsorted(c_key, f_key)  # 兩者皆依 (term, doc) 遞增
        return pos

    def _field_norm(self, field: str) -> np.ndarray | None:
        """欄位 postings 每一筆的 1 − b + b·len_f/avglen_f；該欄位全部為空時為 None。"""
        fi = self.index.fields[field]
        avglen = self.collection_stats(field).avg_len
        if avglen == 0:
            return None
        return 1 - self.b + self.b * fi.doc_len[fi.post_doc].astype(np.float64) / avglen

    def _impact_bm25f_a(self) -> np.ndarray:
        """CONTRACTS §6 `bm25f_a`：tf̃ = Σ_f w_f · tf_f / (1 − b + b·len_f/avglen_f)（b_f = b）；
        term_score = idf(t) · tf̃ / (k1 + tf̃)。各欄位依 api.FIELDS 順序累加（同 stub）。"""
        tf_tilde = np.zeros(len(self._contents.post_doc))
        for f in api.FIELDS:
            norm = self._field_norm(f)
            if norm is None:
                continue
            fi = self.index.fields[f]
            tf_tilde[self._field_positions(f)] += self.field_weights[f] * fi.post_tf.astype(np.float64) / norm
        idf = self._idf_bm25()[self._postings_term()]
        return idf * tf_tilde / (self.k1 + tf_tilde)

    def _impact_bm25f_b(self) -> np.ndarray:
        """CONTRACTS §6 `bm25f_b`：Σ_f w_f · BM25_f(t, d)；BM25_f 用該欄位的 tf、len、avglen，idf 共用 contents 的（D-13）。"""
        out = np.zeros(len(self._contents.post_doc))
        idf_all = self._idf_bm25()
        for f in api.FIELDS:
            norm = self._field_norm(f)
            if norm is None:
                continue
            fi = self.index.fields[f]
            tf = fi.post_tf.astype(np.float64)
            idf = idf_all[np.repeat(np.arange(len(fi.df)), fi.df)]
            bm25_f = idf * tf * (self.k1 + 1) / (tf + self.k1 * norm)
            out[self._field_positions(f)] += self.field_weights[f] * bm25_f
        return out

    def impact(self, model: str) -> np.ndarray:
        """model 的 impact 陣列（與 contents postings 對齊）；第一次呼叫時計算並快取。"""
        api.validate_model(model)
        if model not in self._impacts:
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
        """analyze(text) 的原始 tf 當權重（§5）。"""
        return self.search(dict(Counter(api.analyze(text))), model, k)

    # ---------- explain（T02-05） ----------

    def _tf(self, field: str, row: int, tid: int) -> int:
        """文件 row 在 field 中詞 tid 的 tf（forward CSR 內 term id 遞增，二分搜尋）。"""
        fi = self.index.fields[field]
        lo, hi = int(fi.doc_ptr[row]), int(fi.doc_ptr[row + 1])
        i = lo + int(np.searchsorted(fi.fwd_term[lo:hi], tid))
        return int(fi.fwd_tf[i]) if i < hi and fi.fwd_term[i] == tid else 0

    def _len(self, field: str, row: int) -> int:
        return int(self.index.fields[field].doc_len[row])

    def _scalar_idf_bm25(self, tid: int) -> float:
        n, df = self.index.num_docs, int(self._contents.df[tid])
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def _scalar_idf_vsm(self, tid: int) -> float:
        n, df = self.index.num_docs, int(self._contents.df[tid])
        return math.log10(n / df) if df > 0 else 0.0

    def _doc_norm_vsm(self, row: int) -> float:
        """‖d‖ = sqrt(Σ_t ((1 + log10 tf) · log10(N/df))²)，在 contents 上（與 stub 相同的逐詞累加）。"""
        c = self._contents
        lo, hi = int(c.doc_ptr[row]), int(c.doc_ptr[row + 1])
        total = 0.0
        for t, tf in zip(c.fwd_term[lo:hi].tolist(), c.fwd_tf[lo:hi].tolist()):
            total += ((1 + math.log10(tf)) * self._scalar_idf_vsm(t)) ** 2
        return math.sqrt(total)

    def _parts(self, model: str, tid: int, row: int) -> list[tuple[str, float, dict[str, float]]]:
        """[(欄位, 分到的 term_score, 細節)]；加總 = term_score(t, d)。公式同 CONTRACTS §6 與 stub。"""
        if model == "vsm":
            tf = self._tf("contents", row, tid)
            if tf == 0:
                return []
            idf, d_norm = self._scalar_idf_vsm(tid), self._doc_norm_vsm(row)
            if d_norm == 0:
                return []
            return [("contents", idf * (1 + math.log10(tf)) * idf / d_norm, {"tf": tf, "idf": idf, "doc_norm": d_norm})]
        if model == "bm25":
            tf = self._tf("contents", row, tid)
            if tf == 0:
                return []
            idf, length = self._scalar_idf_bm25(tid), self._len("contents", row)
            avglen = self.collection_stats("contents").avg_len
            norm = 1 - self.b + self.b * length / avglen
            score = idf * tf * (self.k1 + 1) / (tf + self.k1 * norm)
            return [("contents", score, {"tf": tf, "idf": idf, "len": length, "avglen": avglen})]
        per_field = []
        for f in api.FIELDS:
            tf_f = self._tf(f, row, tid)
            if tf_f == 0:
                continue
            len_f, avglen_f = self._len(f, row), self.collection_stats(f).avg_len
            norm_f = 1 - self.b + self.b * len_f / avglen_f
            per_field.append((f, tf_f, len_f, avglen_f, norm_f))
        if not per_field:
            return []
        idf = self._scalar_idf_bm25(tid)
        if model == "bm25f_b":
            return [(f, self.field_weights[f] * (idf * tf_f * (self.k1 + 1) / (tf_f + self.k1 * norm_f)),
                     {"tf": tf_f, "idf": idf, "len": len_f, "avglen": avglen_f, "w": self.field_weights[f]})
                    for f, tf_f, len_f, avglen_f, norm_f in per_field]
        # bm25f_a：先合併 tf 再飽和，本身不可加；依各欄位對 tf̃ 的貢獻按比例分配（API.md）
        field_tf = [(f, self.field_weights[f] * tf_f / norm_f, tf_f, len_f, avglen_f)
                    for f, tf_f, len_f, avglen_f, norm_f in per_field]
        tf_tilde = sum(x[1] for x in field_tf)
        score = idf * tf_tilde / (self.k1 + tf_tilde)
        return [(f, score * part / tf_tilde, {"tf": tf_f, "len": len_f, "avglen": avglen_f,
                                              "w": self.field_weights[f], "idf": idf, "tf_tilde": tf_tilde})
                for f, part, tf_f, len_f, avglen_f in field_tf]

    def explain(self, query: Mapping[str, float], docid: str, model: str) -> api.Explanation:
        """score(d) = Σ_t w_t · term_score(t, d) 逐 (詞, 欄位) 拆解（§5）；各項加總 = search 給的分數。

        詞依字串排序、欄位依 api.FIELDS 順序；不含任何 query 詞的文件 score = 0、items = ()。
        """
        api.validate_model(model)
        q = api.validate_query(query)
        if docid not in self.index.doc_index:
            raise KeyError(f"未知的 docid：{docid}")
        row = self.index.doc_index[docid]
        items = []
        for term in sorted(q):
            tid = self.index.term_id.get(term)
            if tid is None:
                continue
            for f, part, details in self._parts(model, tid, row):
                items.append(api.ExplanationItem(term, f, q[term], q[term] * part, details))
        score = float(sum(item.contribution for item in items))
        return api.Explanation(docid, model, score, tuple(items))


def open_index_engine(corpus_path: Any = None, cfg: Any = None) -> RankEngine:
    """`api.open_engine("index")` 的實作：corpus_path 為 None 時載入磁碟索引，否則在記憶體中建索引。"""
    from qe_ir.engine.analyze import analyzer_from_config
    from qe_ir.core.config import get_config
    from qe_ir.engine.index import build_from_corpus, default_index_dir

    cfg = cfg if cfg is not None else get_config()
    if corpus_path is None:
        version = analyzer_from_config(cfg).version
        index = Index.load(default_index_dir(cfg, version), expect_analyzer_ver=version)
    else:
        index = build_from_corpus(corpus_path, cfg)
    return RankEngine(index, cfg.get("rank", "k1"), cfg.get("rank", "b"), cfg.get("rank", "field_weights"))
