"""`index` 子命令：分欄位與串接 inverted index、forward index、collection 統計、序列化。負責人：A。

T02-02（plans/T02-ranking.md §2）。

- 詞彙表全部欄位共用（排序後的詞 → term id）；每個欄位（五欄 + contents）各有一組 CSR 陣列：
  inverted（`term_ptr`、`post_doc`、`post_tf`，同一詞內 doc 依內部編號遞增）與
  forward（`doc_ptr`、`fwd_term`、`fwd_tf`，同一文件內 term id 遞增），外加 `doc_len`。
- contents 的向量 = 五個欄位向量相加（`analyze()` 的規則不跨越換行，因此等於 `analyze(contents)`）。
- 磁碟格式 `output/indexes/{ds}/{analyzer_ver}/`：`meta.json`、`docids.json`、`vocab.json`、
  `{field}.npz`（`allow_pickle=False` 載入）。不存 k1、b、欄位權重：計分參數在載入引擎時套用。
- 成員 B 只透過 `qe_ir.core.api` 存取（CONTRACTS §5）；本模組不提供 search（T02-03 的 `rank.py`）。
"""

from __future__ import annotations

import argparse
import json
import resource
import shutil
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from qe_ir.core import api

HELP = "索引：build（由 corpus.jsonl 建索引）／info（顯示索引資訊）"

FORMAT_VERSION = 1
FIELD_ARRAYS = ("term_ptr", "post_doc", "post_tf", "doc_ptr", "fwd_term", "fwd_tf", "doc_len")


class IndexFormatError(ValueError):
    """索引檔不合法、版本不符或與 analyzer 不一致。"""


class FieldIndex:
    """單一欄位的 inverted 與 forward CSR。"""

    def __init__(self, arrays: Mapping[str, np.ndarray]) -> None:
        missing = set(FIELD_ARRAYS) - set(arrays)
        if missing:
            raise IndexFormatError(f"欄位索引缺少陣列：{sorted(missing)}")
        self.term_ptr = arrays["term_ptr"]
        self.post_doc = arrays["post_doc"]
        self.post_tf = arrays["post_tf"]
        self.doc_ptr = arrays["doc_ptr"]
        self.fwd_term = arrays["fwd_term"]
        self.fwd_tf = arrays["fwd_tf"]
        self.doc_len = arrays["doc_len"]
        self.df = np.diff(self.term_ptr)
        self.cf = np.bincount(self.fwd_term, weights=self.fwd_tf, minlength=len(self.df)).astype(np.int64)

    @classmethod
    def from_forward(cls, doc_ptr: np.ndarray, fwd_term: np.ndarray, fwd_tf: np.ndarray, vocab_size: int) -> "FieldIndex":
        """由 forward CSR 反轉出 inverted CSR（同一詞內 doc 遞增：stable sort）。"""
        doc_of_entry = np.repeat(np.arange(len(doc_ptr) - 1, dtype=np.int32), np.diff(doc_ptr))
        order = np.argsort(fwd_term, kind="stable")
        term_ptr = np.zeros(vocab_size + 1, dtype=np.int64)
        np.cumsum(np.bincount(fwd_term, minlength=vocab_size), out=term_ptr[1:])
        doc_len = np.bincount(doc_of_entry, weights=fwd_tf, minlength=len(doc_ptr) - 1).astype(np.int32)
        return cls({
            "term_ptr": term_ptr, "post_doc": doc_of_entry[order], "post_tf": fwd_tf[order],
            "doc_ptr": doc_ptr, "fwd_term": fwd_term, "fwd_tf": fwd_tf, "doc_len": doc_len,
        })

    def arrays(self) -> dict[str, np.ndarray]:
        return {name: getattr(self, name) for name in FIELD_ARRAYS}

    def postings(self, term_id: int) -> tuple[np.ndarray, np.ndarray]:
        """(doc 內部編號, tf)。"""
        lo, hi = self.term_ptr[term_id], self.term_ptr[term_id + 1]
        return self.post_doc[lo:hi], self.post_tf[lo:hi]


class Index:
    """分欄位 + 串接索引；提供 CONTRACTS §5 的 docids、doc_vector、collection_stats。"""

    def __init__(self, docids: list[str], vocab: list[str], fields: Mapping[str, FieldIndex],
                 meta: Mapping[str, Any]) -> None:
        self._docids = list(docids)
        self.doc_index = {d: i for i, d in enumerate(self._docids)}
        if len(self.doc_index) != len(self._docids):
            raise IndexFormatError("docid 重複")
        self.vocab = list(vocab)
        self.term_id = {t: i for i, t in enumerate(self.vocab)}
        self.fields = dict(fields)
        self.meta = dict(meta)
        self.analyzer_ver: str = self.meta["analyzer_ver"]
        self._stats: dict[str, api.CollectionStats] = {}

    # ---------- 建構 ----------

    @classmethod
    def build(cls, docs: Iterable[Mapping[str, Any]], analyzer: Callable[[str], list[str]] | None = None,
              analyzer_ver: str | None = None, extra_meta: Mapping[str, Any] | None = None) -> "Index":
        """由 corpus 紀錄（CONTRACTS §2）建索引；analyzer 預設 `api.analyze`。"""
        analyze = analyzer or api.analyze
        version = analyzer_ver or (api.analyzer_ver() if analyzer is None else "custom")
        t0 = time.perf_counter()
        provisional: dict[str, int] = {}
        docids: list[str] = []
        fwd: dict[str, tuple[list[int], list[int], list[int]]] = {f: ([0], [], []) for f in api.FIELDS}
        for doc in docs:
            docids.append(str(doc["id"]))
            for f in api.FIELDS:
                ptr, terms, tfs = fwd[f]
                for term, tf in Counter(analyze(str(doc.get(f) or ""))).items():
                    terms.append(provisional.setdefault(term, len(provisional)))
                    tfs.append(tf)
                ptr.append(len(terms))
        # 詞彙表依字串排序，term id 重新編號
        vocab = sorted(provisional)
        remap = np.empty(len(provisional), dtype=np.int32)
        for new_id, term in enumerate(vocab):
            remap[provisional[term]] = new_id
        fields: dict[str, FieldIndex] = {}
        for f in api.FIELDS:
            ptr, terms, tfs = fwd.pop(f)
            fields[f] = cls._forward_sorted(np.asarray(ptr, np.int64), remap[np.asarray(terms, np.int64)],
                                            np.asarray(tfs, np.int32), len(vocab))
        fields["contents"] = cls._sum_fields([fields[f] for f in api.FIELDS], len(docids), len(vocab))
        meta = {
            "format_version": FORMAT_VERSION,
            "analyzer_ver": version,
            "fields": list(api.ALL_FIELDS),
            "num_docs": len(docids),
            "vocab_size": len(vocab),
            "num_postings": {f: int(len(fi.post_doc)) for f, fi in fields.items()},
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "build_seconds": round(time.perf_counter() - t0, 3),
            **(extra_meta or {}),
        }
        return cls(docids, vocab, fields, meta)

    @staticmethod
    def _forward_sorted(doc_ptr: np.ndarray, terms: np.ndarray, tfs: np.ndarray, vocab_size: int) -> FieldIndex:
        """forward 內每篇文件依 term id 排序後建 FieldIndex。"""
        rows = np.repeat(np.arange(len(doc_ptr) - 1), np.diff(doc_ptr))
        order = np.lexsort((terms, rows))
        return FieldIndex.from_forward(doc_ptr, terms[order].astype(np.int32), tfs[order], vocab_size)

    @staticmethod
    def _sum_fields(parts: list[FieldIndex], num_docs: int, vocab_size: int) -> FieldIndex:
        """contents = 五個欄位的 (doc, term) tf 相加。"""
        rows = np.concatenate([np.repeat(np.arange(num_docs, dtype=np.int64), np.diff(p.doc_ptr)) for p in parts])
        terms = np.concatenate([p.fwd_term for p in parts]).astype(np.int64)
        tfs = np.concatenate([p.fwd_tf for p in parts]).astype(np.int64)
        keys, inverse = np.unique(rows * vocab_size + terms, return_inverse=True)  # 依 (doc, term) 排序
        summed = np.bincount(inverse, weights=tfs).astype(np.int32)
        doc_rows, term_ids = np.divmod(keys, vocab_size)
        doc_ptr = np.zeros(num_docs + 1, dtype=np.int64)
        np.cumsum(np.bincount(doc_rows, minlength=num_docs), out=doc_ptr[1:])
        return FieldIndex.from_forward(doc_ptr, term_ids.astype(np.int32), summed, vocab_size)

    # ---------- 序列化 ----------

    def save(self, directory: Path | str, overwrite: bool = False) -> Path:
        """寫入 directory（先寫到暫存目錄再改名，避免留下不完整的索引）。"""
        directory = Path(directory)
        if directory.exists():
            if not overwrite:
                raise FileExistsError(f"{directory} 已存在；要覆寫請加 --force")
            shutil.rmtree(directory)
        tmp = directory.with_name(directory.name + ".tmp")
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        (tmp / "meta.json").write_text(json.dumps(self.meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (tmp / "docids.json").write_text(json.dumps(self._docids, ensure_ascii=False), encoding="utf-8")
        (tmp / "vocab.json").write_text(json.dumps(self.vocab, ensure_ascii=False), encoding="utf-8")
        for name, fi in self.fields.items():
            np.savez(tmp / f"{name}.npz", **fi.arrays())
        tmp.rename(directory)
        return directory

    @classmethod
    def load(cls, directory: Path | str, expect_analyzer_ver: str | None = None) -> "Index":
        """讀取索引；format 版本或 analyzer_ver 不符時 raise IndexFormatError。"""
        directory = Path(directory)
        if not (directory / "meta.json").is_file():
            raise FileNotFoundError(f"{directory} 不是索引目錄（找不到 meta.json）；請先執行 `index build`")
        meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        if meta.get("format_version") != FORMAT_VERSION:
            raise IndexFormatError(f"索引格式版本 {meta.get('format_version')} 不符（需要 {FORMAT_VERSION}）；請重建")
        if expect_analyzer_ver is not None and meta.get("analyzer_ver") != expect_analyzer_ver:
            raise IndexFormatError(f"索引的 analyzer_ver {meta.get('analyzer_ver')} 與目前的 {expect_analyzer_ver} 不同；請重建")
        docids = json.loads((directory / "docids.json").read_text(encoding="utf-8"))
        vocab = json.loads((directory / "vocab.json").read_text(encoding="utf-8"))
        fields = {}
        for name in meta["fields"]:
            with np.load(directory / f"{name}.npz", allow_pickle=False) as npz:
                fields[name] = FieldIndex({k: npz[k] for k in npz.files})
        return cls(docids, vocab, fields, meta)

    # ---------- CONTRACTS §5 ----------

    def docids(self) -> list[str]:
        return list(self._docids)

    @property
    def num_docs(self) -> int:
        return len(self._docids)

    def _field(self, field: str) -> FieldIndex:
        api.validate_field(field)
        return self.fields[field]

    def doc_vector(self, docid: str, field: str = "contents") -> dict[str, int]:
        """文件某欄位的 term → tf（詞來自 `analyze(欄位文字)`）。"""
        fi = self._field(field)
        row = self.doc_index[docid]  # 未知 docid → KeyError
        lo, hi = fi.doc_ptr[row], fi.doc_ptr[row + 1]
        return {self.vocab[t]: int(tf) for t, tf in zip(fi.fwd_term[lo:hi].tolist(), fi.fwd_tf[lo:hi].tolist())}

    def collection_stats(self, field: str = "contents") -> api.CollectionStats:
        """N、df、cf、總詞數、平均長度（N 含該欄位為空的文件）。"""
        fi = self._field(field)
        if field not in self._stats:
            present = np.flatnonzero(fi.df)
            total = int(fi.cf.sum())
            self._stats[field] = api.CollectionStats(
                field=field,
                num_docs=self.num_docs,
                df={self.vocab[i]: int(fi.df[i]) for i in present.tolist()},
                cf={self.vocab[i]: int(fi.cf[i]) for i in present.tolist()},
                total_terms=total,
                avg_len=total / self.num_docs if self.num_docs else 0.0,
            )
        return self._stats[field]


# ---------- 子命令 ----------

def default_index_dir(cfg: Any, analyzer_ver: str) -> Path:
    """`[index] dir / {dataset} / {analyzer_ver}`。"""
    return cfg.path("index", "dir") / cfg.get("data", "dataset") / analyzer_ver


def build_from_corpus(corpus_path: Path | str, cfg: Any = None) -> Index:
    """讀 corpus.jsonl 建索引（analyzer 依 cfg 的 `[analyze]`），meta 記錄 corpus 路徑與 sha256。"""
    from qe_ir.engine.analyze import analyzer_from_config
    from qe_ir.experiments.runs import file_sha256

    analyzer = analyzer_from_config(cfg)
    corpus_path = Path(corpus_path)
    with corpus_path.open(encoding="utf-8") as fh:
        docs = (json.loads(line) for line in fh if line.strip())
        return Index.build(docs, analyzer.analyze, analyzer.version, extra_meta={
            "analyzer_settings": analyzer.settings,
            "corpus": {"path": str(corpus_path), "sha256": file_sha256(corpus_path)},
        })


def _dir_size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.iterdir() if p.is_file())


def add_arguments(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("build", help="由 corpus.jsonl 建索引")
    p.add_argument("--corpus", type=Path, default=None, help="corpus.jsonl（預設 [data] processed_dir/corpus.jsonl）")
    p.add_argument("--out", type=Path, default=None, help="索引目錄（預設 [index] dir/{dataset}/{analyzer_ver}）")
    p.add_argument("--force", action="store_true", help="索引目錄已存在時覆寫")
    p = sub.add_parser("info", help="顯示索引的 meta 與大小")
    p.add_argument("--dir", type=Path, default=None, help="索引目錄（預設 [index] dir/{dataset}/{analyzer_ver}）")


def run(args: argparse.Namespace) -> int:
    from qe_ir.engine.analyze import analyzer_from_config
    from qe_ir.core.config import load_config

    cfg = load_config()
    version = analyzer_from_config(cfg).version
    if args.action == "build":
        corpus = args.corpus or cfg.path("data", "processed_dir") / "corpus.jsonl"
        out = args.out or default_index_dir(cfg, version)
        if out.exists() and not args.force:
            print(f"{out} 已存在；要覆寫請加 --force", file=sys.stderr)
            return 1
        t0 = time.perf_counter()
        index = build_from_corpus(corpus, cfg)
        t_build = time.perf_counter() - t0
        index.save(out, overwrite=args.force)
        t_total = time.perf_counter() - t0
        peak_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # Linux：KiB
        print(f"已寫出 {out}")
        print(f"文件 {index.num_docs}、詞彙 {len(index.vocab)}、contents postings {index.meta['num_postings']['contents']}")
        print(f"建索引 {t_build:.1f} s、含存檔 {t_total:.1f} s、RSS 峰值 {peak_mib:.0f} MiB、"
              f"大小 {_dir_size(out) / 2**20:.1f} MiB")
        return 0
    directory = args.dir or default_index_dir(cfg, version)
    index = Index.load(directory)
    print(json.dumps(index.meta, ensure_ascii=False, indent=2))
    print(f"大小 {_dir_size(directory) / 2**20:.1f} MiB；目前 analyzer_ver {version}"
          + ("（一致）" if index.analyzer_ver == version else "（不一致，請重建）"))
    return 0
