"""`data` 子命令：WANDS 原始資料的 schema 探查（T01-01）。

原始資料手動下載至 `dataset/raw/`（見 docs/DATA.md）；路徑取自 `config.toml` 的
`[data] raw_dir` 與 `[data] license_file`。讀法比照官方 `read_dataset.ipynb`：
`pandas.read_csv(path, sep="\\t")`。

`build`／`validate`／`stats` 由 T01-02～T01-04 實作。
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import Counter
from pathlib import Path
from typing import Any

HELP = "WANDS 資料：inspect（schema 探查）；build／validate／stats 尚未實作"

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
    """把 inspect_raw 的結果轉成 Markdown（供人閱讀；docs/data_report.md 引用其數字）。"""
    import json

    out = ["# WANDS schema 探查輸出（自動產生）", ""]
    for name, info in findings["files"].items():
        out += [f"## {name}", "", "```json", json.dumps(info, ensure_ascii=False, indent=2), "```", ""]
    for key in ("text_flags", "text_style", "features", "category", "labels", "query_class",
                "query_length_tokens", "samples", "license"):
        out += [f"## {key}", "", "```json",
                json.dumps(findings[key], ensure_ascii=False, indent=2, default=str), "```", ""]
    return "\n".join(out)


# ---------- 子命令介面（CONTRACTS §1.3） ----------

def add_arguments(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("inspect", help="schema 探查：檢查原始 CSV 並輸出 Markdown 報告")
    p.add_argument("--out", type=Path, default=None,
                   help="報告輸出路徑（預設 <output_dir>/data/schema_inspect.md）")
    for name in ("build", "validate", "stats"):
        sub.add_parser(name, help="尚未實作")


def run(args: argparse.Namespace) -> int:
    from qe_ir.config import load_config

    if args.action != "inspect":
        print(f"data {args.action}：尚未實作")
        return 2
    cfg = load_config()
    raw_dir = cfg.path("data", "raw_dir")
    license_path = cfg.path("data", "license_file")
    for name in EXPECTED_COLUMNS:
        if not (raw_dir / name).is_file():
            print(f"找不到 {raw_dir / name}；請依 docs/DATA.md 手動下載 WANDS")
            return 1
    findings = inspect_raw(raw_dir, license_path)
    out = args.out or cfg.path("paths", "output_dir") / "data" / "schema_inspect.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_report(findings), encoding="utf-8")
    print(f"已寫出 {out}")
    return 0
