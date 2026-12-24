"""`data` 子命令：WANDS 原始資料的探查、轉檔、驗證與統計（T01-01～T01-04）。

原始資料手動下載至 `dataset/raw/`（見 docs/specs/DATA.md）；路徑取自 `config.toml` 的
`[data] raw_dir` 與 `[data] license_file`。讀法比照官方 `read_dataset.ipynb`：
`pandas.read_csv(path, sep="\\t")`（WANDS 有以 `"..."` 包住、內含 `""` 的欄位，需要 CSV 引號處理）。

- `inspect`：schema 探查（T01-01）。
- `build`：queries.tsv → corpus.jsonl → qrels.tsv（T01-03、T01-02；格式依 CONTRACTS §2，規則依 D-09、D-23）。
- `validate`：處理後資料的驗證器（T01-04）。
- `stats`：資料統計 CSV（T01-04；長度一律以 `analyze()` 計算）。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

HELP = "WANDS 資料：inspect（schema 探查）／build（轉檔）／validate（驗證）／stats（統計 CSV）"

# DATA.md 的預期 schema（官方 README 與論文所述的資料事實，不是可調參數）
EXPECTED_COLUMNS: dict[str, list[str]] = {
    "product.csv": [
        "product_id", "product_name", "product_class", "category_hierarchy",
        "product_description", "product_features", "rating_count",
        "average_rating", "review_count",
    ],
    "query.csv": ["query_id", "query", "query_class"],
    "label.csv": ["id", "query_id", "product_id", "label"],
}
EXPECTED_ROWS: dict[str, int] = {
    "product.csv": 42_994,
    "query.csv": 480,
    "label.csv": 233_448,
}
EXPECTED_LABELS = {"Exact", "Partial", "Irrelevant"}

LFS_PREFIX = b"version https://git-lfs.github.com/spec/v1"
HTML_TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9]*(?:\s[^<>]*)?/?>")
HTML_ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z]+);")
CONTROL_CHAR = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


# ---------- 檔案層級檢查（不依賴 pandas） ----------

def is_lfs_pointer(path: Path) -> bool:
    """檔案是否為 Git LFS 指標檔（小檔且以 LFS spec 開頭）。"""
    with path.open("rb") as fh:
        head = fh.read(len(LFS_PREFIX))
    return head == LFS_PREFIX


def detect_encoding(path: Path) -> dict[str, Any]:
    """以嚴格 UTF-8 解碼整個檔案；回報 BOM、是否含非 ASCII 與 CRLF。"""
    raw = path.read_bytes()
    info: dict[str, Any] = {
        "bytes": len(raw),
        "bom": raw.startswith(b"\xef\xbb\xbf"),
        "crlf": b"\r\n" in raw,
        "non_ascii": any(b > 0x7F for b in raw),
    }
    try:
        raw.decode("utf-8")
        info["utf8_ok"] = True
    except UnicodeDecodeError as exc:
        info["utf8_ok"] = False
        info["utf8_error"] = str(exc)
    return info


def detect_delimiter(path: Path, n_lines: int = 50) -> str:
    """以 csv.Sniffer 在前幾行判斷分隔符號（候選：tab、逗號、|、;）。"""
    with path.open(encoding="utf-8", newline="") as fh:
        sample = "".join(fh.readline() for _ in range(n_lines))
    return csv.Sniffer().sniff(sample, delimiters="\t,|;").delimiter


def count_physical_lines(path: Path) -> int:
    """實體行數（含 header）；與 pandas 列數比較可看出是否有跨行的引號欄位。"""
    with path.open("rb") as fh:
        return sum(1 for _ in fh)


# ---------- 讀取（比照 read_dataset.ipynb） ----------

def normalize_column(name: str) -> str:
    """欄名正規化：去頭尾空白、內部空白改底線（實際檔案為 `category hierarchy`）。"""
    return re.sub(r"\s+", "_", name.strip())


def read_tables(raw_dir: Path, keep_default_na: bool = True) -> dict[str, Any]:
    """照 notebook 的讀法讀入三個 CSV，回傳 {檔名: DataFrame}（保留原始欄名）。"""
    import pandas as pd

    return {
        name: pd.read_csv(raw_dir / name, sep="\t", keep_default_na=keep_default_na)
        for name in EXPECTED_COLUMNS
    }


# ---------- 內容檢查 ----------

def _text_flags(series) -> dict[str, int]:
    s = series.dropna().astype(str)
    return {
        "html_tag": int(s.str.contains(HTML_TAG).sum()),
        "html_entity": int(s.str.contains(HTML_ENTITY).sum()),
        "control_char": int(s.str.contains(CONTROL_CHAR).sum()),
        "non_ascii": int(s.map(lambda x: any(ord(c) > 127 for c in x)).sum()),
        "newline": int(s.str.contains(r"[\r\n]").sum()),
        "leading_trailing_ws": int((s != s.str.strip()).sum()),
    }


def inspect_features(series) -> dict[str, Any]:
    """`product_features`：以 `|` 切 pair、以第一個 `:` 切 attribute/value。"""
    s = series.dropna().astype(str)
    pairs = s.str.split("|")
    n_pairs = pairs.map(len)
    all_pairs = [p for row in pairs for p in row]
    no_colon = sum(1 for p in all_pairs if ":" not in p)
    multi_colon = sum(1 for p in all_pairs if p.count(":") > 1)
    empty_value = sum(1 for p in all_pairs if ":" in p and p.split(":", 1)[1].strip() == "")
    empty_attr = sum(1 for p in all_pairs if ":" in p and p.split(":", 1)[0].strip() == "")
    tight = sum(1 for p in all_pairs if re.match(r"^[^ :]+:[^ ]", p))  # attr:value（多為數值）
    spaced = sum(1 for p in all_pairs if " : " in p)                   # attr : value（多為類別）
    yes_no = sum(1 for p in all_pairs if re.search(r" : (yes|no)$", p))
    attrs = Counter(p.split(":", 1)[0] for p in all_pairs if ":" in p)
    return {
        "rows": int(len(s)),
        "pairs_total": len(all_pairs),
        "pairs_per_row_min": int(n_pairs.min()),
        "pairs_per_row_median": float(n_pairs.median()),
        "pairs_per_row_max": int(n_pairs.max()),
        "pairs_without_colon": no_colon,
        "pairs_with_multiple_colons": multi_colon,
        "pairs_with_empty_value": empty_value,
        "pairs_with_empty_attribute": empty_attr,
        "pairs_tight_colon": tight,
        "pairs_spaced_colon": spaced,
        "pairs_yes_no_value": yes_no,
        "rows_with_pair_without_colon": int(pairs.map(lambda r: any(":" not in x for x in r)).sum()),
        "distinct_attributes": len(attrs),
        "top_attributes": attrs.most_common(10),
        "examples_multi_colon": [p for p in all_pairs if p.count(":") > 1][:3],
        "examples_no_colon": [p for p in all_pairs if ":" not in p][:3],
    }


def inspect_category(series) -> dict[str, Any]:
    """`category_hierarchy`：以 ` / `（前後有空白）分層的深度分布與第一層分類。

    層名本身可能含不帶空白的 `/`（例如 `A/V Component Shelving`），故以 ` / ` 切分。
    """
    s = series.dropna().astype(str)
    levels = s.str.split(" / ")
    bare_split = s.str.split("/").map(len).sum()
    inner = sorted({x for lv in levels for x in lv if "/" in x})
    depth = levels.map(len)
    return {
        "rows": int(len(s)),
        "depth_distribution": {int(k): int(v) for k, v in sorted(depth.value_counts().items())},
        "top_level": Counter(lv[0].strip() for lv in levels).most_common(10),
        "has_empty_level": int(levels.map(lambda lv: any(x.strip() == "" for x in lv)).sum()),
        "has_padded_level": int(levels.map(lambda lv: any(x != x.strip() for x in lv)).sum()),
        "levels_total_split_on_spaced_slash": int(levels.map(len).sum()),
        "levels_total_split_on_bare_slash": int(bare_split),
        "level_names_containing_slash": inner,
        "rows_with_uppercase": int(s.str.contains("[A-Z]").sum()),
    }


def inspect_text_style(product, query) -> dict[str, Any]:
    """文字是否已轉小寫、預先斷詞（標點前後加空白），供 D-10 `analyze()` 參考。"""
    out: dict[str, Any] = {}
    for name, s in [
        ("product_name", product["product_name"]), ("product_class", product["product_class"]),
        ("product_description", product["product_description"]),
        ("product_features", product["product_features"]), ("query", query["query"]),
    ]:
        s = s.dropna().astype(str)
        out[name] = {
            "rows": int(len(s)),
            "rows_with_uppercase": int(s.str.contains("[A-Z]").sum()),
            "rows_with_spaced_punct": int(s.str.contains(r" [,.%'] ").sum()),
        }
    cls = product["product_class"].dropna().astype(str)
    out["product_class_multi_valued"] = int(cls.str.contains(r"\|").sum())
    out["product_class_multi_examples"] = cls[cls.str.contains(r"\|")].head(3).tolist()
    out["product_class_distinct"] = int(cls.nunique())
    out["product_name_duplicated"] = int(product["product_name"].duplicated().sum())
    return out


def inspect_labels(product, query, label) -> dict[str, Any]:
    """標註一致性：id 唯一、外鍵、重複標註、label 分布、每個 query 的相關數。"""
    pair = label[["query_id", "product_id"]]
    dup_mask = pair.duplicated(keep=False)
    dup_pairs = label[dup_mask]
    conflicting = (
        dup_pairs.groupby(["query_id", "product_id"])["label"].nunique().gt(1).sum()
        if len(dup_pairs) else 0
    )
    relevant = label[label["label"].isin(["Exact", "Partial"])]
    rel_per_q = relevant.groupby("query_id").size()
    exact_per_q = label[label["label"] == "Exact"].groupby("query_id").size()
    judged_per_q = label.groupby("query_id").size()
    all_qids = set(query["query_id"])
    return {
        "product_id_unique": bool(product["product_id"].is_unique),
        "query_id_unique": bool(query["query_id"].is_unique),
        "label_id_unique": bool(label["id"].is_unique),
        "label_values": {str(k): int(v) for k, v in label["label"].value_counts(dropna=False).items()},
        "unexpected_label_values": sorted(set(label["label"].dropna()) - EXPECTED_LABELS),
        "label_product_not_in_corpus": int((~label["product_id"].isin(product["product_id"])).sum()),
        "label_query_not_in_queries": int((~label["query_id"].isin(query["query_id"])).sum()),
        "queries_without_labels": sorted(all_qids - set(label["query_id"])),
        "duplicate_pair_rows": int(dup_mask.sum()),
        "duplicate_pairs": int(pair[dup_mask].drop_duplicates().shape[0]),
        "duplicate_pairs_conflicting": int(conflicting),
        "duplicate_pair_size_distribution": {
            int(k): int(v) for k, v in
            dup_pairs.groupby(["query_id", "product_id"]).size().value_counts().sort_index().items()
        },
        "duplicate_pairs_queries": int(dup_pairs["query_id"].nunique()),
        "conflicting_examples": [
            {"query_id": int(q), "product_id": int(d), "labels": list(v)}
            for (q, d), v in dup_pairs.sort_values("id").groupby(["query_id", "product_id"])["label"]
            if len(set(v)) > 1
        ],
        "queries_without_relevant": sorted(all_qids - set(rel_per_q.index)),
        "queries_without_exact": len(all_qids - set(exact_per_q.index)),
        "judged_per_query": _describe(judged_per_q),
        "relevant_per_query": _describe(rel_per_q.reindex(sorted(all_qids), fill_value=0)),
        "products_judged": int(label["product_id"].nunique()),
        "products_never_judged": sorted(int(x) for x in set(product["product_id"]) - set(label["product_id"])),
        "query_id_range": [int(query["query_id"].min()), int(query["query_id"].max())],
        "product_id_range": [int(product["product_id"].min()), int(product["product_id"].max())],
        "queries_fewest_judgements": {
            int(k): int(v) for k, v in judged_per_q.nsmallest(5).items()
        },
        "rating_columns_missing_together": bool(
            (product["rating_count"].isna() == product["average_rating"].isna()).all()
            and (product["rating_count"].isna() == product["review_count"].isna()).all()
        ),
    }


def _describe(series) -> dict[str, float]:
    return {
        "min": float(series.min()), "median": float(series.median()),
        "mean": round(float(series.mean()), 2), "max": float(series.max()),
    }


def inspect_license(path: Path) -> dict[str, Any]:
    """LICENSE 的授權種類（只認常見的 MIT／Apache／CC 標頭）。"""
    text = path.read_text(encoding="utf-8")
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    kind = "unknown"
    for pat, name in [
        (r"^MIT License", "MIT"),
        (r"Apache License", "Apache-2.0"),
        (r"Creative Commons", "Creative Commons"),
    ]:
        if re.search(pat, text, re.M):
            kind = name
            break
    copyright_line = next((ln.strip() for ln in text.splitlines() if ln.startswith("Copyright")), "")
    return {"kind": kind, "first_line": first, "copyright": copyright_line}


def inspect_raw(raw_dir: Path, license_path: Path, n_samples: int = 3) -> dict[str, Any]:
    """執行 T01-01 的全部檢查，回傳結構化結果。"""
    files: dict[str, Any] = {}
    for name in EXPECTED_COLUMNS:
        path = raw_dir / name
        files[name] = {
            "lfs_pointer": is_lfs_pointer(path),
            "encoding": detect_encoding(path),
            "delimiter": detect_delimiter(path),
            "physical_lines": count_physical_lines(path),
        }

    tables = read_tables(raw_dir)
    strict = read_tables(raw_dir, keep_default_na=False)
    for name, df in tables.items():
        expected = EXPECTED_COLUMNS[name]
        actual = list(df.columns)
        normalized = [normalize_column(c) for c in actual]
        files[name].update({
            "rows": int(len(df)),
            "expected_rows": EXPECTED_ROWS[name],
            "columns": actual,
            "columns_differing_only_in_spelling": {
                c: n for c, n in zip(actual, normalized) if c != n and n in expected
            },
            "missing_columns": [c for c in expected if c not in normalized],
            "extra_columns": [c for c in normalized if c not in expected],
            "column_order_matches": normalized == expected,
            "dtypes": {c: str(t) for c, t in df.dtypes.items()},
            "nulls": {c: int(v) for c, v in df.isna().sum().items()},
            # keep_default_na=False 下仍為空字串的數量；與 nulls 的差即「NA」等字串被誤判為缺值
            "empty_strings_strict": {
                c: int((strict[name][c].astype(str).str.strip() == "").sum()) for c in actual
            },
        })

    # 之後的內容檢查一律使用正規化欄名
    product, query, label = (
        tables[n].rename(columns=normalize_column)
        for n in ("product.csv", "query.csv", "label.csv")
    )
    text_cols = ["product_name", "product_class", "category_hierarchy",
                 "product_description", "product_features"]
    samples = product.sample(n=n_samples, random_state=0)
    return {
        "files": files,
        "text_flags": {c: _text_flags(product[c]) for c in text_cols} | {
            "query": _text_flags(query["query"]),
            "query_class": _text_flags(query["query_class"]),
        },
        "features": inspect_features(product["product_features"]),
        "category": inspect_category(product["category_hierarchy"]),
        "labels": inspect_labels(product, query, label),
        "text_style": inspect_text_style(product, query),
        "query_class": {
            "missing": query.loc[query["query_class"].isna(), ["query_id", "query"]].to_dict(orient="records"),
            "distinct": int(query["query_class"].nunique()),
            "top": query["query_class"].value_counts().head(5).to_dict(),
            "in_product_class": int(query["query_class"].dropna().isin(
                set(product["product_class"].dropna())).sum()),
        },
        "query_length_tokens": _describe(query["query"].str.split().map(len)),
        "samples": {
            "product": samples[text_cols].to_dict(orient="records"),
            "query": query.head(n_samples).to_dict(orient="records"),
            "html_examples": product.loc[
                product["product_description"].fillna("").str.contains(HTML_TAG),
                "product_description",
            ].head(n_samples).str.slice(0, 200).tolist(),
            "entity_examples": product.loc[
                product["product_description"].fillna("").str.contains(HTML_ENTITY),
                "product_description",
            ].head(n_samples).str.slice(0, 200).tolist(),
        },
        "license": inspect_license(license_path),
    }


def render_report(findings: dict[str, Any]) -> str:
    """把 inspect_raw 的結果轉成 Markdown（供人閱讀；docs/reports/data_report.md 引用其數字）。"""
    import json

    out = ["# WANDS schema 探查輸出（自動產生）", ""]
    for name, info in findings["files"].items():
        out += [f"## {name}", "", "```json", json.dumps(info, ensure_ascii=False, indent=2), "```", ""]
    for key in ("text_flags", "text_style", "features", "category", "labels", "query_class",
                "query_length_tokens", "samples", "license"):
        out += [f"## {key}", "", "```json",
                json.dumps(findings[key], ensure_ascii=False, indent=2, default=str), "```", ""]
    return "\n".join(out)




# ---------- 轉檔共用（T01-02、T01-03） ----------

QUERIES_FILE = "queries.tsv"
CORPUS_FILE = "corpus.jsonl"
QRELS_FILE = "qrels.tsv"
QUERIES_HEADER = ("qid", "query", "query_class")
# corpus 欄位 ← product.csv 的實際欄名（`category hierarchy` 中間是空格；data_report §2）
CORPUS_SOURCE = {
    "name": "product_name",
    "class": "product_class",
    "category": "category hierarchy",
    "description": "product_description",
    "features": "product_features",
}
DEDUP_RULES = ("max", "last", "majority")
BUILD_PARTS = ("queries", "corpus", "qrels")


def read_raw(path: Path):
    """讀一個原始 CSV：全部欄位為字串、缺值為空字串（qid、docid 不經過 int／NaN）。

    分隔符號與引號處理同 `read_dataset.ipynb`（tab；`"..."` 內的 `""` 還原為 `"`）。
    """
    import pandas as pd

    return pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False)


def _check_tsv_field(value: str, what: str) -> str:
    if "\t" in value or "\n" in value or "\r" in value:
        raise ValueError(f"{what} 含有 tab 或換行，無法寫成 TSV：{value!r}")
    return value


# ---------- T01-03 queries ----------

def build_queries(query_df) -> list[dict[str, str]]:
    """query.csv → [{"qid", "query", "query_class"}]；列序同原始檔，原文照抄，缺值為空字串。"""
    out = [
        {"qid": r["query_id"], "query": r["query"], "query_class": r["query_class"]}
        for r in query_df.to_dict(orient="records")
    ]
    seen: set[str] = set()
    for q in out:
        for key in QUERIES_HEADER:
            _check_tsv_field(q[key], f"query {q['qid']} 的 {key}")
        if q["qid"] in seen:
            raise ValueError(f"qid 重複：{q['qid']}")
        seen.add(q["qid"])
    return out


def write_queries(queries: list[dict[str, str]], path: Path) -> Path:
    """寫出 queries.tsv（CONTRACTS §2：`qid\\tquery\\tquery_class`，含 header，UTF-8）。"""
    lines = ["\t".join(QUERIES_HEADER)]
    lines += ["\t".join(q[k] for k in QUERIES_HEADER) for q in queries]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def read_queries(path: Path) -> list[dict[str, str]]:
    """讀 queries.tsv（不做引號處理：TSV 內容即原文）。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    out = []
    for line in lines[1:]:
        cols = line.split("\t")
        cols += [""] * (len(header) - len(cols))
        out.append(dict(zip(header, cols)))
    return out


# ---------- T01-02 corpus ----------

def category_levels(category: str) -> list[str]:
    """以 ` / `（前後有空白）切分類層級；層名內不帶空白的 `/`（如 `A/V Component Shelving`）不切開。"""
    return category.split(" / ") if category else []


def filter_features(
    features: str, drop_values: Iterable[str], attr_only_values: Iterable[str]
) -> tuple[str, dict[str, int]]:
    """features 篩選（D-09；規則逐條見 plans/.done.T01-data.md §2）。

    - 以 `|` 切 pair；以第一個 `:` 切 attribute／value 並各自去頭尾空白（`a:b` 與 `a : b` 相同）。
    - value ∈ drop_values → 整個 pair 丟掉；value ∈ attr_only_values → 只留 attribute
      （attribute 為空則丟掉）；其他 pair 與沒有 `:` 的片段保留原文（只去頭尾空白）。
    - 保留的片段以 `|` 接回。

    Returns:
        (篩選後字串, {"pairs": 總 pair 數, "dropped": 丟掉的 pair 數, "attr_only": 只留 attribute 的 pair 數})
    """
    drop, attr_only = set(drop_values), set(attr_only_values)
    counts = {"pairs": 0, "dropped": 0, "attr_only": 0}
    if not features:
        return "", counts
    kept: list[str] = []
    for pair in features.split("|"):
        counts["pairs"] += 1
        if ":" in pair:
            attr, value = (x.strip() for x in pair.split(":", 1))
            if value in drop:
                counts["dropped"] += 1
                continue
            if value in attr_only:
                if attr:
                    counts["attr_only"] += 1
                    kept.append(attr)
                else:
                    counts["dropped"] += 1
                continue
        kept.append(pair.strip())
    return "|".join(kept), counts


def make_contents(doc: Mapping[str, str]) -> str:
    """串接欄位 contents：五個欄位依 `api.FIELDS` 順序以換行串接（CONTRACTS §2）。"""
    from qe_ir.core.api import FIELDS

    return "\n".join(doc[f] for f in FIELDS)


def build_corpus(
    product_df, drop_values: Iterable[str], attr_only_values: Iterable[str]
) -> tuple[list[dict[str, str]], dict[str, int]]:
    """product.csv → corpus 文件（CONTRACTS §2 的 key 順序）；回傳 (文件, features 計數)。"""
    from qe_ir.core.api import FIELDS

    drop, attr_only = list(drop_values), list(attr_only_values)
    docs: list[dict[str, str]] = []
    totals = {"pairs": 0, "dropped": 0, "attr_only": 0}
    seen: set[str] = set()
    for r in product_df.to_dict(orient="records"):
        doc = {"id": r["product_id"]}
        if doc["id"] in seen:
            raise ValueError(f"product_id 重複：{doc['id']}")
        seen.add(doc["id"])
        for field in FIELDS:
            doc[field] = r[CORPUS_SOURCE[field]]
        doc["features"], counts = filter_features(doc["features"], drop, attr_only)
        for k, v in counts.items():
            totals[k] += v
        doc["contents"] = make_contents(doc)
        docs.append(doc)
    return docs, totals


def write_corpus(docs: list[dict[str, str]], path: Path) -> Path:
    """寫出 corpus.jsonl（UTF-8、不轉義非 ASCII、每行一篇）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for doc in docs:
            fh.write(json.dumps(doc, ensure_ascii=False) + "\n")
    return path


def read_corpus(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


# ---------- T01-03 qrels ----------

def _dedup(entries: list[tuple[int, int]], rule: str) -> int:
    """同一 (qid, docid) 的多筆 (label id, grade) → 一個 grade（D-23）。"""
    if rule == "max":
        return max(g for _, g in entries)
    if rule == "last":
        return max(entries)[1]
    if rule == "majority":
        votes = Counter(g for _, g in entries)
        return max(votes, key=lambda g: (votes[g], g))  # 票數最多；平手取最高 grade
    raise ValueError(f"未知的 qrels_dedup：{rule!r}（可用 {', '.join(DEDUP_RULES)}）")


def build_qrels(
    label_df, qid_order: list[str], grade_map: Mapping[str, int], rule: str
) -> tuple[list[tuple[str, str, int]], dict[str, int]]:
    """label.csv → [(qid, docid, grade)]，機械式映射 + 去重。

    qid 依 `qid_order`（queries.tsv 的順序），同一 qid 內 docid 以字串升冪。
    未知 label、label 的 qid 不在 query.csv、label id 不是整數 → raise ValueError。

    Returns:
        (qrels 列, {"labels": 去重前筆數, "pairs": 去重後筆數, "duplicate_pairs": 重複的組數,
                    "conflicting_pairs": 標註互相矛盾的組數})
    """
    if rule not in DEDUP_RULES:
        raise ValueError(f"未知的 qrels_dedup：{rule!r}（可用 {', '.join(DEDUP_RULES)}）")
    order = {q: i for i, q in enumerate(qid_order)}
    groups: dict[tuple[str, str], list[tuple[int, int]]] = {}
    for r in label_df.to_dict(orient="records"):
        if r["label"] not in grade_map:
            raise ValueError(f"label id {r['id']} 的 label {r['label']!r} 不在 [eval] grade_map 中")
        if r["query_id"] not in order:
            raise ValueError(f"label id {r['id']} 的 query_id {r['query_id']} 不在 query.csv 中")
        try:
            label_id = int(r["id"])
        except ValueError as exc:
            raise ValueError(f"label id 不是整數：{r['id']!r}") from exc
        groups.setdefault((r["query_id"], r["product_id"]), []).append((label_id, int(grade_map[r["label"]])))
    rows = [(q, d, _dedup(e, rule)) for (q, d), e in groups.items()]
    rows.sort(key=lambda x: (order[x[0]], x[1]))
    stats = {
        "labels": int(len(label_df)),
        "pairs": len(rows),
        "duplicate_pairs": sum(1 for e in groups.values() if len(e) > 1),
        "conflicting_pairs": sum(1 for e in groups.values() if len({g for _, g in e}) > 1),
    }
    return rows, stats


def write_qrels(rows: list[tuple[str, str, int]], path: Path) -> Path:
    """寫出 qrels.tsv（TREC：`qid 0 docid grade`，以空白分隔）。"""
    for q, d, _ in rows:
        if any(c.isspace() for c in q + d) or not q or not d:
            raise ValueError(f"qid／docid 不可為空或含空白：{q!r} {d!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{q} 0 {d} {g}\n" for q, d, g in rows), encoding="utf-8")
    return path


def read_qrels(path: Path) -> list[tuple[str, str, int]]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        cols = line.split()
        if len(cols) != 4 or cols[1] != "0":
            raise ValueError(f"{path}:{n} 不是 `qid 0 docid grade`：{line!r}")
        out.append((cols[0], cols[2], int(cols[3])))
    return out


# ---------- build ----------

def build(cfg, raw_dir: Path, out_dir: Path, only: str | None = None) -> dict[str, Any]:
    """依 queries → corpus → qrels 的順序轉檔；`only` 只產出其中一個。回傳各項計數。"""
    parts = BUILD_PARTS if only is None else (only,)
    summary: dict[str, Any] = {}
    query_df = read_raw(raw_dir / "query.csv")
    queries = build_queries(query_df)
    if "queries" in parts:
        write_queries(queries, out_dir / QUERIES_FILE)
        summary["queries"] = len(queries)
    if "corpus" in parts:
        docs, feats = build_corpus(
            read_raw(raw_dir / "product.csv"),
            cfg.get("data", "features_drop_values"),
            cfg.get("data", "features_attr_only_values"),
        )
        write_corpus(docs, out_dir / CORPUS_FILE)
        summary["documents"] = len(docs)
        summary["features"] = feats
    if "qrels" in parts:
        rows, stats = build_qrels(
            read_raw(raw_dir / "label.csv"),
            [q["qid"] for q in queries],
            cfg.get("eval", "grade_map"),
            cfg.get("data", "qrels_dedup"),
        )
        write_qrels(rows, out_dir / QRELS_FILE)
        summary["qrels"] = stats
    return summary


# ---------- T01-04 驗證器 ----------

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


def _check(results: list, name: str, problems: list[str], level_if_bad: str = FAIL, limit: int = 10) -> None:
    if problems:
        more = f"（共 {len(problems)} 項）" if len(problems) > limit else ""
        results.append((level_if_bad, name, "；".join(problems[:limit]) + more))
    else:
        results.append((PASS, name, ""))


def validate(
    processed_dir: Path, grade_map: Mapping[str, int], binary_threshold: int,
    expansion_dir: Path | None = None,
) -> list[tuple[str, str, str]]:
    """檢查 processed_dir 的 corpus、queries、qrels（以及 expansion_dir 的評估用擴展檔）。

    Returns:
        [(PASS|WARN|FAIL, 檢查名稱, 說明)]；有 FAIL 代表資料不能用。
    """
    from qe_ir.core.api import FIELDS

    res: list[tuple[str, str, str]] = []
    docs = read_corpus(processed_dir / CORPUS_FILE)
    queries = read_queries(processed_dir / QUERIES_FILE)
    qrels = read_qrels(processed_dir / QRELS_FILE)
    keys = ["id", *FIELDS, "contents"]

    ids = Counter(str(d.get("id")) for d in docs)
    _check(res, "corpus: id 唯一", [f"id {i} 出現 {n} 次" for i, n in ids.items() if n > 1])
    _check(res, "corpus: 欄位齊全且為字串", [
        f"id {d.get('id')}" for d in docs
        if list(d) != keys or not all(isinstance(v, str) for v in d.values())
    ])
    _check(res, "corpus: contents = 五個欄位串接", [
        f"id {d['id']}" for d in docs
        if list(d) == keys and d["contents"] != make_contents(d)
    ])
    _check(res, "corpus: 文字不全為空", [
        f"id {d['id']}" for d in docs if list(d) == keys and not any(d[f].strip() for f in FIELDS)
    ], WARN)

    qids = Counter(q["qid"] for q in queries)
    _check(res, "queries: qid 唯一且非空", [
        f"qid {q!r} 出現 {n} 次" for q, n in qids.items() if n > 1 or not q
    ])
    _check(res, "queries: query 文字非空", [f"qid {q['qid']}" for q in queries if not q["query"].strip()])

    doc_ids, qid_set, grades = set(ids), set(qids), set(grade_map.values())
    pairs = Counter((q, d) for q, d, _ in qrels)
    _check(res, "qrels: (qid, docid) 唯一", [f"({q}, {d})" for (q, d), n in pairs.items() if n > 1])
    _check(res, "qrels: docid 在 corpus 中", [f"({q}, {d})" for q, d, _ in qrels if d not in doc_ids])
    _check(res, "qrels: qid 在 queries 中", sorted({q for q, _, _ in qrels if q not in qid_set}))
    _check(res, "qrels: grade 為 grade_map 的值", [f"({q}, {d}) = {g}" for q, d, g in qrels if g not in grades])

    judged = {q for q, _, _ in qrels}
    relevant = {q for q, _, g in qrels if g >= binary_threshold}
    _check(res, "qrels: 每個 query 都有標註", [
        f"qid {q['qid']}" for q in queries if q["qid"] not in judged
    ], WARN)
    _check(res, f"qrels: 每個 query 至少一個 grade ≥ {binary_threshold} 的文件", [
        f"qid {q['qid']}（{q['query']}）" for q in queries if q["qid"] in judged and q["qid"] not in relevant
    ], WARN)

    if expansion_dir is None or not expansion_dir.is_dir():
        res.append((PASS, "expansions: 評估用擴展檔的 qid", f"略過：{expansion_dir} 不存在"))
    else:
        files = sorted(expansion_dir.glob("*.jsonl"))
        bad: list[str] = []
        for f in files:
            with f.open(encoding="utf-8") as fh:
                for n, line in enumerate(fh, 1):
                    if not line.strip():
                        continue
                    qid = json.loads(line).get("qid")
                    if qid is None:
                        bad.append(f"{f.name}:{n} qid 為 null")
                    elif str(qid) not in qid_set:
                        bad.append(f"{f.name}:{n} qid {qid} 不在 queries 中")
        _check(res, f"expansions: 評估用擴展檔的 qid（{len(files)} 個檔案）", bad)
    return res


# ---------- T01-04 統計 ----------

def stats_rows(processed_dir: Path, binary_threshold: int) -> list[tuple[str, int, int]]:
    """長度分布（以 `analyze()` 計算）→ [(statistic, value, count)]。

    statistic：`query_length`、`relevant_per_query`（grade ≥ binary_threshold 的文件數）、
    `field_length:<欄位>`（五個欄位與 contents）。value 為長度或文件數，count 為出現次數。
    """
    from qe_ir.core.api import ALL_FIELDS, analyze

    docs = read_corpus(processed_dir / CORPUS_FILE)
    queries = read_queries(processed_dir / QUERIES_FILE)
    qrels = read_qrels(processed_dir / QRELS_FILE)
    dists: dict[str, Counter] = {"query_length": Counter(len(analyze(q["query"])) for q in queries)}
    rel = Counter(q for q, _, g in qrels if g >= binary_threshold)
    dists["relevant_per_query"] = Counter(rel.get(q["qid"], 0) for q in queries)
    for field in ALL_FIELDS:
        dists[f"field_length:{field}"] = Counter(len(analyze(d[field])) for d in docs)
    return [(name, v, c) for name, dist in dists.items() for v, c in sorted(dist.items())]


def write_stats(rows: list[tuple[str, int, int]], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["statistic", "value", "count"])
        w.writerows(rows)
    return path


# ---------- 子命令介面（CONTRACTS §1.3） ----------

def add_arguments(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("inspect", help="schema 探查：檢查原始 CSV 並輸出 Markdown 報告")
    p.add_argument("--out", type=Path, default=None,
                   help="報告輸出路徑（預設 <output_dir>/data/schema_inspect.md）")
    p = sub.add_parser("build", help="轉檔：queries.tsv → corpus.jsonl → qrels.tsv")
    p.add_argument("--only", choices=BUILD_PARTS, default=None, help="只產出其中一個檔案")
    p.add_argument("--raw-dir", type=Path, default=None, help="原始 CSV 目錄（預設 [data] raw_dir）")
    p.add_argument("--out-dir", type=Path, default=None, help="輸出目錄（預設 [data] processed_dir）")
    p = sub.add_parser("validate", help="驗證處理後的 corpus、queries、qrels 與評估用擴展檔")
    p.add_argument("--dir", type=Path, default=None, help="處理後資料目錄（預設 [data] processed_dir）")
    p.add_argument("--expansion-dir", type=Path, default=None, help="擴展檔目錄（預設 [qe] expansion_dir）")
    p = sub.add_parser("stats", help="資料統計 CSV（query 長度、每個 query 的相關文件數、各欄位長度）")
    p.add_argument("--dir", type=Path, default=None, help="處理後資料目錄（預設 [data] processed_dir）")
    p.add_argument("--out", type=Path, default=None, help="輸出路徑（預設 <output_dir>/data/data_stats.csv）")


def run(args: argparse.Namespace) -> int:
    from qe_ir.core.config import load_config

    cfg = load_config()
    if args.action == "inspect":
        return _run_inspect(cfg, args)
    processed = getattr(args, "dir", None) or cfg.path("data", "processed_dir")
    if args.action == "build":
        return _run_build(cfg, args)
    if args.action == "validate":
        results = validate(processed, cfg.get("eval", "grade_map"), cfg.get("eval", "binary_threshold"),
                           args.expansion_dir or cfg.path("qe", "expansion_dir"))
        for level, name, detail in results:
            print(f"{level}  {name}" + (f"：{detail}" if detail else ""))
        n_fail = sum(1 for r in results if r[0] == FAIL)
        n_warn = sum(1 for r in results if r[0] == WARN)
        print(f"結果：{n_fail} FAIL、{n_warn} WARN")
        return 1 if n_fail else 0
    out = args.out or cfg.path("paths", "output_dir") / "data" / "data_stats.csv"
    write_stats(stats_rows(processed, cfg.get("eval", "binary_threshold")), out)
    print(f"已寫出 {out}")
    return 0


def _run_inspect(cfg, args: argparse.Namespace) -> int:
    raw_dir = cfg.path("data", "raw_dir")
    license_path = cfg.path("data", "license_file")
    for name in EXPECTED_COLUMNS:
        if not (raw_dir / name).is_file():
            print(f"找不到 {raw_dir / name}；請依 docs/specs/DATA.md 手動下載 WANDS")
            return 1
    findings = inspect_raw(raw_dir, license_path)
    out = args.out or cfg.path("paths", "output_dir") / "data" / "schema_inspect.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_report(findings), encoding="utf-8")
    print(f"已寫出 {out}")
    return 0


def _run_build(cfg, args: argparse.Namespace) -> int:
    raw_dir = args.raw_dir or cfg.path("data", "raw_dir")
    out_dir = args.out_dir or cfg.path("data", "processed_dir")
    for name in ("query.csv", "product.csv", "label.csv"):
        if not (raw_dir / name).is_file():
            print(f"找不到 {raw_dir / name}；請依 docs/specs/DATA.md 手動下載 WANDS")
            return 1
    summary = build(cfg, raw_dir, out_dir, args.only)
    if "queries" in summary:
        print(f"queries：{summary['queries']} 個 → {out_dir / QUERIES_FILE}")
    if "documents" in summary:
        f = summary["features"]
        print(f"corpus：{summary['documents']} 篇 → {out_dir / CORPUS_FILE}")
        print(f"  features pair：共 {f['pairs']}，丟掉 {f['dropped']}，只留 attribute {f['attr_only']}")
    if "qrels" in summary:
        q = summary["qrels"]
        print(f"qrels：去重前 {q['labels']} 筆，去重後 {q['pairs']} 筆 → {out_dir / QRELS_FILE}")
        print(f"  重複 {q['duplicate_pairs']} 組（其中 {q['conflicting_pairs']} 組標註互相矛盾），"
              f"規則 {cfg.get('data', 'qrels_dedup')}")
    return 0
