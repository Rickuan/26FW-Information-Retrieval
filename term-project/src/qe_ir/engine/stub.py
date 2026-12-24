"""fixture 上的暴力法 stub 引擎（T00-03）：VSM、BM25、BM25F-a、BM25F-b 的參考實作。

- 直接照 CONTRACTS §6 的公式以迴圈計算；不建任何索引，每次查詢都重新掃過全部文件。
  可讀性優先於效能，只適用於 fixture 規模的資料。
- 正式引擎（T02-02～T02-05）在 fixture 上必須與本檔的分數一致（誤差 ≤ 1e-6，CONTRACTS §7）。
- idf 與 VSM 權重方案依 DECISIONS（2026-12-11 D-13）：
  * BM25 類：idf(t) = ln(1 + (N − df + 0.5) / (df + 0.5))（Lucene 版），df 與 N 取自串接欄位 contents。
  * VSM：文件端 ltc（(1 + log10 tf) · log10(N/df)，再除以文件向量長度）；query 端乘上 idf。
- 內建簡易 `analyze()`：轉小寫後取連續的字母數字（不含底線）。T02-01 起已不是預設 analyzer：
  引擎預設透過 `qe_ir.core.api.analyze`（正式版，D-10）斷詞；簡易版保留，只供 `stub.test.py` 測試它本身。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from qe_ir.core import api

# ---------- 簡易 analyzer（T02-01 之前的替代品） ----------

_ANALYZER_SETTINGS = {"name": "stub", "lowercase": True, "token_pattern": r"[^\W_]+"}
_TOKEN = re.compile(_ANALYZER_SETTINGS["token_pattern"])


def analyze(text: str) -> list[str]:
    """轉小寫，取連續的字母數字（Unicode）。例：`"A/V Component"` → `['a', 'v', 'component']`。"""
    return _TOKEN.findall(text.lower())


def analyzer_ver() -> str:
    """簡易 analyzer 設定的 hash。"""
    blob = json.dumps(_ANALYZER_SETTINGS, sort_keys=True).encode("utf-8")
    return "stub-" + hashlib.sha1(blob).hexdigest()[:12]


# ---------- 引擎 ----------

class StubEngine:
    """暴力法引擎：所有統計量在查詢時以迴圈現算。"""

    def __init__(
        self,
        docs: list[dict[str, str]],
        k1: float,
        b: float,
        field_weights: Mapping[str, float],
        analyzer: Callable[[str], list[str]] | None = None,
        analyzer_version: str | None = None,
    ) -> None:
        """
        Args:
            docs: CONTRACTS §2 的 corpus 紀錄（含 id、五個欄位與 contents）。
            k1, b: CONTRACTS §6 固定值（來自 config [rank]）。
            field_weights: 欄位權重 w_f（來自 config [rank.field_weights]）。
            analyzer: 斷詞函式；None 時用 `api.analyze`（全系統唯一文字處理）。
                手算案例測試會注入空白斷詞，讓公式驗證不受 analyzer 版本影響。
            analyzer_version: 與 analyzer 對應的版本字串；None 時用 `api.analyzer_ver()`。
        """
        missing = set(api.FIELDS) - set(field_weights)
        if missing:
            raise ValueError(f"field_weights 缺少欄位：{sorted(missing)}")
        self.docs: dict[str, dict[str, str]] = {}
        for doc in docs:
            docid = str(doc["id"])
            if docid in self.docs:
                raise ValueError(f"重複的 docid：{docid}")
            self.docs[docid] = {f: str(doc.get(f) or "") for f in api.ALL_FIELDS}
        self.k1 = float(k1)
        self.b = float(b)
        self.field_weights = {f: float(field_weights[f]) for f in api.FIELDS}
        self._analyze = analyzer or api.analyze
        self.analyzer_ver = analyzer_version or (api.analyzer_ver() if analyzer is None else "custom")

    @classmethod
    def from_jsonl(cls, path: Path | str, **kwargs: Any) -> "StubEngine":
        with Path(path).open(encoding="utf-8") as fh:
            docs = [json.loads(line) for line in fh if line.strip()]
        return cls(docs, **kwargs)

    def docids(self) -> list[str]:
        return sorted(self.docs)

    def doc(self, docid: str) -> dict[str, str]:
        """商品的原始欄位（僅供顯示，API.md `doc`）。"""
        if docid not in self.docs:
            raise KeyError(f"未知的 docid：{docid}")
        return api.doc_fields({"id": docid, **self.docs[docid]})

    # ----- 文件與集合統計（CONTRACTS §5 doc_vector、collection_stats） -----

    def doc_vector(self, docid: str, field: str = "contents") -> dict[str, int]:
        """文件指定欄位的 term → tf。"""
        api.validate_field(field)
        if docid not in self.docs:
            raise KeyError(f"未知的 docid：{docid}")
        return dict(Counter(self._analyze(self.docs[docid][field])))

    def _len(self, docid: str, field: str) -> int:
        return sum(self.doc_vector(docid, field).values())

    def collection_stats(self, field: str = "contents") -> api.CollectionStats:
        """N、df、cf、總詞數、平均長度；平均長度的分母是全部 N 篇（含該欄位為空者）。"""
        api.validate_field(field)
        df: Counter[str] = Counter()
        cf: Counter[str] = Counter()
        for docid in self.docs:
            vec = self.doc_vector(docid, field)
            df.update(vec.keys())
            cf.update(vec)
        n = len(self.docs)
        total = sum(cf.values())
        return api.CollectionStats(field, n, dict(df), dict(cf), total, total / n if n else 0.0)

    # ----- idf（DECISIONS 2026-12-11 D-13） -----

    def _df(self, term: str) -> int:
        """df 一律取自串接欄位 contents（D-13）。"""
        return sum(1 for docid in self.docs if term in self.doc_vector(docid, "contents"))

    def _idf_bm25(self, term: str) -> float:
        """BM25 類共用：idf = ln(1 + (N − df + 0.5) / (df + 0.5))。"""
        n, df = len(self.docs), self._df(term)
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def _idf_vsm(self, term: str) -> float:
        """VSM：idf = log10(N / df)；df = 0 時為 0（該詞不在任何文件中）。"""
        n, df = len(self.docs), self._df(term)
        return math.log10(n / df) if df > 0 else 0.0

    def _avglen(self, field: str) -> float:
        return self.collection_stats(field).avg_len

    # ----- 各 model 的 term_score，回傳 [(欄位, 分數, 細節)]；分數加總 = term_score(t, d) -----

    def _parts_bm25(self, term: str, docid: str) -> list[tuple[str, float, dict]]:
        """CONTRACTS §6 `bm25`：在 contents 上
        idf(t) · tf·(k1+1) / (tf + k1·(1 − b + b·len/avglen))。"""
        tf = self.doc_vector(docid, "contents").get(term, 0)
        if tf == 0:
            return []
        idf = self._idf_bm25(term)
        length, avglen = self._len(docid, "contents"), self._avglen("contents")
        norm = 1 - self.b + self.b * length / avglen
        score = idf * tf * (self.k1 + 1) / (tf + self.k1 * norm)
        return [("contents", score, {"tf": tf, "idf": idf, "len": length, "avglen": avglen})]

    def _parts_bm25f_a(self, term: str, docid: str) -> list[tuple[str, float, dict]]:
        """CONTRACTS §6 `bm25f_a`：
        tf̃ = Σ_f w_f · tf_f / (1 − b_f + b_f·len_f/avglen_f)，b_f = b；
        term_score = idf(t) · tf̃ / (k1 + tf̃)。
        欄位拆解（explain 用）：依各欄位對 tf̃ 的貢獻比例分配 term_score。"""
        field_tf: dict[str, float] = {}
        details: dict[str, dict] = {}
        for f in api.FIELDS:
            tf_f = self.doc_vector(docid, f).get(term, 0)
            if tf_f == 0:
                continue
            len_f, avglen_f = self._len(docid, f), self._avglen(f)
            norm_f = 1 - self.b + self.b * len_f / avglen_f
            field_tf[f] = self.field_weights[f] * tf_f / norm_f
            details[f] = {"tf": tf_f, "len": len_f, "avglen": avglen_f, "w": self.field_weights[f]}
        if not field_tf:
            return []
        tf_tilde = sum(field_tf.values())
        idf = self._idf_bm25(term)
        score = idf * tf_tilde / (self.k1 + tf_tilde)
        return [
            (f, score * part / tf_tilde, {**details[f], "idf": idf, "tf_tilde": tf_tilde})
            for f, part in field_tf.items()
        ]

    def _parts_bm25f_b(self, term: str, docid: str) -> list[tuple[str, float, dict]]:
        """CONTRACTS §6 `bm25f_b`：Σ_f w_f · BM25_f(t, d)；
        BM25_f 用該欄位自己的 tf、len、avglen，idf 共用 contents 的 idf（D-13）。"""
        parts = []
        idf = None
        for f in api.FIELDS:
            tf_f = self.doc_vector(docid, f).get(term, 0)
            if tf_f == 0:
                continue
            idf = self._idf_bm25(term) if idf is None else idf
            len_f, avglen_f = self._len(docid, f), self._avglen(f)
            norm_f = 1 - self.b + self.b * len_f / avglen_f
            bm25_f = idf * tf_f * (self.k1 + 1) / (tf_f + self.k1 * norm_f)
            parts.append((f, self.field_weights[f] * bm25_f,
                          {"tf": tf_f, "idf": idf, "len": len_f, "avglen": avglen_f,
                           "w": self.field_weights[f]}))
        return parts

    def _doc_norm_vsm(self, docid: str) -> float:
        """VSM 文件向量長度 ‖d‖ = sqrt(Σ_t ((1 + log10 tf) · log10(N/df))²)，在 contents 上。"""
        total = 0.0
        for t, tf in self.doc_vector(docid, "contents").items():
            total += ((1 + math.log10(tf)) * self._idf_vsm(t)) ** 2
        return math.sqrt(total)

    def _parts_vsm(self, term: str, docid: str) -> list[tuple[str, float, dict]]:
        """CONTRACTS §6 `vsm` + DECISIONS 2026-12-11 D-13：
        term_score = idf(t) · (1 + log10 tf) · idf(t) / ‖d‖，idf = log10(N/df)。
        前一個 idf 是 query 端權重，後面是 ltc 文件權重；query 長度正規化不影響排序，省略。"""
        tf = self.doc_vector(docid, "contents").get(term, 0)
        if tf == 0:
            return []
        idf = self._idf_vsm(term)
        d_norm = self._doc_norm_vsm(docid)
        if d_norm == 0:
            return []
        score = idf * (1 + math.log10(tf)) * idf / d_norm
        return [("contents", score, {"tf": tf, "idf": idf, "doc_norm": d_norm})]

    def _parts(self, term: str, docid: str, model: str) -> list[tuple[str, float, dict]]:
        return {
            "vsm": self._parts_vsm,
            "bm25": self._parts_bm25,
            "bm25f_a": self._parts_bm25f_a,
            "bm25f_b": self._parts_bm25f_b,
        }[model](term, docid)

    # ----- CONTRACTS §5 search、search_text、explain -----

    def explain(self, query: Mapping[str, float], docid: str, model: str) -> api.Explanation:
        """score(d) = Σ_t w_t · term_score(t, d)（§5），逐 (詞, 欄位) 拆解。"""
        api.validate_model(model)
        q = api.validate_query(query)
        if docid not in self.docs:
            raise KeyError(f"未知的 docid：{docid}")
        items = []
        for term in sorted(q):
            for f, part, details in self._parts(term, docid, model):
                items.append(api.ExplanationItem(term, f, q[term], q[term] * part, details))
        score = float(sum(item.contribution for item in items))
        return api.Explanation(docid, model, score, tuple(items))

    def search(self, query: Mapping[str, float], model: str, k: int = 1000) -> list[tuple[str, float]]:
        """對每一篇文件以 explain 算分（保證兩者一致），只回傳分數 > 0 的文件，依 §5 排序取前 k。"""
        api.validate_model(model)
        api.validate_k(k)
        q = api.validate_query(query)
        scores = {}
        for docid in self.docs:
            score = self.explain(q, docid, model).score
            if score > 0:
                scores[docid] = score
        return api.rank(scores, k)

    def search_text(self, text: str, model: str, k: int = 1000) -> list[tuple[str, float]]:
        """analyze(text) → tf → search（§5）。"""
        return self.search(dict(Counter(self._analyze(text))), model, k)
