"""語意檢索（B2，規格 3.3）。

- 透過 `load_vectorstore`（或 `open_vectorstore`）取得 FAISS 向量庫，並唯讀開啟 `DocStore`。
- 查詢 `k_each * 3` 筆 passage，依 `docid` 去重保留最高分，再依 `(-score, docid)` 排序取前 `k` 篇。
"""
from __future__ import annotations

from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import PrivateAttr

from rag.config import get_config, paths
from rag.docstore import DocStore
from rag.vectorstore import load_vectorstore, open_vectorstore

SOURCE = "semantic"


class SemanticRetriever(BaseRetriever):
    """回傳 top-k 篇不重複 docid 的最佳 passage；metadata 依規格 1.4。"""

    k: int
    _vectorstore: Any = PrivateAttr(default=None)
    _docstore: Any = PrivateAttr(default=None)

    @classmethod
    def from_config(cls, cfg: dict[str, Any] | None = None) -> SemanticRetriever:
        """從 config 載入向量庫與 DocStore；建置未完成時由 vectorstore 拋出 BuildNotDoneError。"""
        active_cfg = cfg or get_config()
        use_fixtures = bool(active_cfg["runtime"]["use_fixtures"])
        p = paths(use_fixtures, active_cfg)
        r = cls(k=int(active_cfg["retrieval"]["k_each"]))
        r._vectorstore = (
            load_vectorstore(use_fixtures)
            if cfg is None
            else open_vectorstore(p["vectorstore_dir"], p["build_meta"], active_cfg)
        )
        r._docstore = DocStore(p["docstore"])
        return r

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun | None = None,
    ) -> list[Document]:
        if not query.strip():
            return []
        raw = self._vectorstore.similarity_search_with_score(query, k=self.k * 3)
        best_by_doc: dict[int, tuple[float, Document]] = {}
        for passage_doc, raw_score in raw:
            score = float(raw_score)
            docid = int(passage_doc.metadata["docid"])
            prev = best_by_doc.get(docid)
            if prev is None or score > prev[0]:
                best_by_doc[docid] = (score, passage_doc)

        ranked = sorted(best_by_doc.items(), key=lambda item: (-item[1][0], item[0]))[: self.k]
        out: list[Document] = []
        for rank, (docid, (score, passage_doc)) in enumerate(ranked, 1):
            doc = self._docstore.get_doc(docid)
            out.append(Document(
                page_content=passage_doc.page_content,
                metadata={
                    "docid": docid,
                    "trec_id": doc.trec_id,
                    "url": doc.url or "",
                    "pid": int(passage_doc.metadata["pid"]),
                    "score": score,
                    "rank": rank,
                    "sources": [SOURCE],
                },
            ))
        return out
