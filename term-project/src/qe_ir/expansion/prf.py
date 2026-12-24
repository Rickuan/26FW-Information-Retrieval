"""Pseudo-relevance feedback expanders: Rocchio and RM3 (T05-05, T05-06).

Accesses the index exclusively through the `api.py` engine interface
(`search`, `doc_vector`, `collection_stats`) and never re-analyzes index terms
(Porter stemming is non-idempotent).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from qe_ir.core import api
from qe_ir.core.config import Config
from qe_ir.expansion.llm import normalize_weights, write_expansions_jsonl


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _bm25_idf(num_docs: int, df: int) -> float:
    """Lucene-style non-negative IDF matching D-13."""
    return math.log(1.0 + (num_docs - df + 0.5) / (df + 0.5))


class RocchioExpander:
    """Rocchio pseudo-relevance feedback expander (D-20).

    Uses TF-IDF (`tf * idf`) document vectors from the engine's `contents` field.
    Original-query mixing is delegated to `qe.compose()` via `lambda_rocchio`
    (CONTRACTS §3).
    """

    def __init__(
        self,
        engine: Any,
        *,
        fb_docs: int = 10,
        fb_terms: int = 20,
        gamma: float = 0.0,
        feedback_model: str = "bm25",
    ) -> None:
        if fb_docs < 1:
            raise ValueError(f"fb_docs must be >= 1, got {fb_docs}")
        if fb_terms < 1:
            raise ValueError(f"fb_terms must be >= 1, got {fb_terms}")
        if gamma < 0.0:
            raise ValueError(f"gamma must be >= 0, got {gamma}")
        self.engine = engine
        self.fb_docs = int(fb_docs)
        self.fb_terms = int(fb_terms)
        self.gamma = float(gamma)
        self.feedback_model = feedback_model

    @classmethod
    def from_config(cls, engine: Any, cfg: Config) -> RocchioExpander:
        return cls(
            engine,
            fb_docs=int(cfg.get("qe", "rocchio_fb_docs", 10)),
            fb_terms=int(cfg.get("qe", "rocchio_fb_terms", 20)),
            gamma=float(cfg.get("qe", "rocchio_gamma", 0.0)),
            feedback_model=str(cfg.get("qe", "feedback_model", "bm25")),
        )

    def _tfidf_centroid(self, docids: Sequence[str], stats: Any) -> dict[str, float]:
        if not docids:
            return {}
        n = stats.num_docs
        sums: dict[str, float] = defaultdict(float)
        for docid in docids:
            vec = self.engine.doc_vector(docid, "contents")
            for term, tf in vec.items():
                if tf > 0:
                    df = stats.df.get(term, 0)
                    sums[term] += float(tf) * _bm25_idf(n, df)
        scale = 1.0 / len(docids)
        return {term: val * scale for term, val in sums.items()}

    def expand(
        self,
        query: str,
        *,
        nonrel_docids: Sequence[str] = (),
    ) -> tuple[dict[str, float], dict[str, float]]:
        """Return `(orig, expansion)` normalized distributions for `query`."""
        orig = normalize_weights(Counter(api.analyze(query)))
        if not orig:
            return {}, {}

        hits = self.engine.search(orig, self.feedback_model, k=self.fb_docs)
        if not hits:
            return orig, {}

        stats = self.engine.collection_stats("contents")
        pos = self._tfidf_centroid([docid for docid, _ in hits], stats)
        if self.gamma > 0.0 and nonrel_docids:
            neg = self._tfidf_centroid(nonrel_docids, stats)
            for term, w in neg.items():
                pos[term] = pos.get(term, 0.0) - self.gamma * w

        # Clamp negatives to 0, keep top fb_terms, normalize to sum 1.0
        expansion = normalize_weights(pos, top_n=self.fb_terms)
        return orig, expansion

    def expand_batch(
        self,
        queries: Sequence[Mapping[str, str]],
        output_path: Path | str | None = None,
    ) -> list[dict[str, Any]]:
        """Generate CONTRACTS §3 expansion records for a batch of queries."""
        records: list[dict[str, Any]] = []
        av = self.engine.analyzer_ver
        params = {
            "fb_docs": self.fb_docs,
            "fb_terms": self.fb_terms,
            "gamma": self.gamma,
        }
        ts = _utc_now_iso()
        for row in queries:
            qid = str(row["qid"])
            query = str(row["query"])
            orig, expansion = self.expand(query)
            records.append(
                {
                    "qid": qid,
                    "query": query,
                    "method": "rocchio",
                    "orig": orig,
                    "expansion": expansion,
                    "raw": None,
                    "meta": {
                        "analyzer_ver": av,
                        "params": params,
                        "feedback_model": self.feedback_model,
                        "ts": ts,
                    },
                }
            )
        if output_path is not None:
            write_expansions_jsonl(output_path, records)
        return records


class RM3Expander:
    """RM1/RM3 pseudo-relevance feedback expander (D-21).

    Computes `P(w|R) = sum_{d in fb_docs} P(w|d) * P(d|q)` where `P(d|q)` is the
    linearly normalized feedback BM25 score and `P(w|d)` is MLE (`tf / len(d)`).
    Original-query interpolation is delegated to `qe.compose()` via `lambda_rm3`
    (CONTRACTS §3).
    """

    def __init__(
        self,
        engine: Any,
        *,
        fb_docs: int = 10,
        fb_terms: int = 20,
        feedback_model: str = "bm25",
    ) -> None:
        if fb_docs < 1:
            raise ValueError(f"fb_docs must be >= 1, got {fb_docs}")
        if fb_terms < 1:
            raise ValueError(f"fb_terms must be >= 1, got {fb_terms}")
        self.engine = engine
        self.fb_docs = int(fb_docs)
        self.fb_terms = int(fb_terms)
        self.feedback_model = feedback_model

    @classmethod
    def from_config(cls, engine: Any, cfg: Config) -> RM3Expander:
        return cls(
            engine,
            fb_docs=int(cfg.get("qe", "rm3_fb_docs", 10)),
            fb_terms=int(cfg.get("qe", "rm3_fb_terms", 20)),
            feedback_model=str(cfg.get("qe", "feedback_model", "bm25")),
        )

    def expand(self, query: str) -> tuple[dict[str, float], dict[str, float]]:
        """Return `(orig, expansion)` normalized distributions for `query`."""
        orig = normalize_weights(Counter(api.analyze(query)))
        if not orig:
            return {}, {}

        hits = [(docid, score) for docid, score in self.engine.search(orig, self.feedback_model, k=self.fb_docs) if score > 0]
        if not hits:
            return orig, {}

        total_score = sum(score for _, score in hits)
        if total_score <= 0.0:
            return orig, {}

        rm1: dict[str, float] = defaultdict(float)
        for docid, score in hits:
            p_d_q = score / total_score
            vec = self.engine.doc_vector(docid, "contents")
            doc_len = sum(tf for tf in vec.values() if tf > 0)
            if doc_len <= 0:
                continue
            for term, tf in vec.items():
                if tf > 0:
                    rm1[term] += (float(tf) / doc_len) * p_d_q

        expansion = normalize_weights(rm1, top_n=self.fb_terms)
        return orig, expansion

    def expand_batch(
        self,
        queries: Sequence[Mapping[str, str]],
        output_path: Path | str | None = None,
    ) -> list[dict[str, Any]]:
        """Generate CONTRACTS §3 expansion records for a batch of queries."""
        records: list[dict[str, Any]] = []
        av = self.engine.analyzer_ver
        params = {
            "fb_docs": self.fb_docs,
            "fb_terms": self.fb_terms,
        }
        ts = _utc_now_iso()
        for row in queries:
            qid = str(row["qid"])
            query = str(row["query"])
            orig, expansion = self.expand(query)
            records.append(
                {
                    "qid": qid,
                    "query": query,
                    "method": "rm3",
                    "orig": orig,
                    "expansion": expansion,
                    "raw": None,
                    "meta": {
                        "analyzer_ver": av,
                        "params": params,
                        "feedback_model": self.feedback_model,
                        "ts": ts,
                    },
                }
            )
        if output_path is not None:
            write_expansions_jsonl(output_path, records)
        return records
