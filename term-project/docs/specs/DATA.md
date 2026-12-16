# WANDS 資料

> 本檔由成員 A 維護（T01-01）。與實際資料不符時，依 [AGENTS.md](../../AGENTS.md) 停下回報後再更新。探查細節見 [data_report.md](../reports/data_report.md)。

## 來源、授權與引用

| 項目 | 內容 |
|---|---|
| 來源 URL | https://github.com/wayfair/WANDS |
| 取得的 commit | `3b74dcf4ba29ab8ff3e6a50b5b09fc627cb882b5`（`main`，2022-01-18，「Review (#1)」）；三個 CSV 的 git blob SHA 與此 commit 的 `dataset/` 相同 |
| 取得日期 | 2026-12-11 |
| 取得方式 | 手動下載；不提供 `data download` 子命令 |
| 授權條款 | MIT License（`Copyright (c) 2021 ecir2022`），見 `dataset/LICENSE`（D-08） |
| 本機路徑 | `dataset/raw/`（`config.toml` 的 `[data] raw_dir`）；`dataset/LICENSE` 為官方原檔（`data inspect` 讀取）；`dataset/read_dataset.ipynb` 為**選配**的官方範例，程式不需要它；整個 `dataset/` 不進版控 |

**手動下載步驟**：指令見 [README 快速開始第 2 步](../../README.md#2-下載-wandscommit-3b74dcf)（三個 CSV 放到 `dataset/raw/`、`LICENSE` 放到 `dataset/`，並以 `git hash-object` 核對）。`read_dataset.ipynb` 為選配，程式不需要它。下載後可執行 `uv run python src/main.py data inspect` 確認列數與欄位。

| 檔案 | git blob SHA | 位元組 |
|---|---|---|
| product.csv | `a415f7295dc0d90b3163ef606da611a4e9ddeca8` | 90,621,131 |
| query.csv | `acb3c1f4cf1b775f494225afec79ec2163fc3e03` | 19,942 |
| label.csv | `2c09a0d7b1f77f6040deb5873b5a90b8ef1e3ae9` | 5,736,234 |

**引用格式**（ECIR 2022；依官方 README）：

> Yan Chen, Shujian Liu, Zheng Liu, Weiyi Sun, Linas Baltrunas, and Benjamin Schroeder. 2022. WANDS: Dataset for Product Search Relevance Assessment. In *Proceedings of the 44th European Conference on Information Retrieval (ECIR 2022)*.

```bibtex
@InProceedings{wands,
  title     = {WANDS: Dataset for Product Search Relevance Assessment},
  author    = {Chen, Yan and Liu, Shujian and Liu, Zheng and Sun, Weiyi and Baltrunas, Linas and Schroeder, Benjamin},
  booktitle = {Proceedings of the 44th European Conference on Information Retrieval},
  year      = {2022},
  numpages  = {12}
}
```

## 已確認（官方 README + T01-01 探查）

- 規模：42,994 個商品、480 個 query、233,448 筆標註。
- 三個檔案皆為 **tab 分隔、UTF-8（無 BOM）、LF 換行**，不是 Git LFS 指標檔；讀法比照 `read_dataset.ipynb`：`pandas.read_csv(path, sep="\t")`。
- label ∈ {Exact, Partial, Irrelevant}；`product_id` 唯一，label 的 `product_id` 全部在 product.csv 中。
- `category hierarchy` 以 ` / `（前後有空白）分層；少數層名本身含有 `/`（例：`A/V Component Shelving`）。
- `product_features` 為 `|` 分隔的 attribute:value pair；`:` 有 `attr:value` 與 `attr : value` 兩種寫法。
- `product_class` 可能有多個值，以 `|` 分隔（2,247 列）。
- name、description、features、query 已轉小寫並預先斷詞；class 與 category 保留大小寫。
- 授權：MIT（D-08）。

## 實際欄位

| 檔案 | 欄位（依檔案順序） | 備註 |
|---|---|---|
| `product.csv` | product_id、product_name、product_class、**`category hierarchy`**、product_description、product_features、rating_count、average_rating、review_count | 欄名 `category hierarchy` 中間是**空格**（官方 README 寫作 `category_hierarchy`）；缺值：class 2,852、category 1,556、description 6,008、三個 rating 欄 9,452 |
| `query.csv` | query_id、query、query_class | `query_class` 存在，6 個缺值；`query_id` 為 0～487，有缺號 |
| `label.csv` | id、query_id、product_id、label | 無缺值 |

## 已知的資料問題與處理方式（D-23；結果見 [data_report.md §7](../reports/data_report.md#7-處理結果t01-02t01-042026-12-15)）

- 1,467 組 (query, product) 重複標註，其中 14 組標註互相矛盾 → qrels 依 `[data] qrels_dedup`（預設 `max`，取最高 grade）去重；預設值，可在 config 修改。
- query 366（`drudge report`）沒有任何 Exact 或 Partial → qrels 照實輸出；T01-04 驗證器只警告、不失敗。
- 部分欄位以 CSV 引號包住（214 個 category、3 個 query），讀取時須做 CSV 引號處理（`pandas.read_csv` 預設即是）；處理後的檔案為還原後的原文。

## 仍需驗證

- （無；T01-01 的待驗證項目都已確認）

## 備註

- `query_class` 存在，T07-02（B）可以使用；有 6 個 query 沒有值。
- 評論全文不在 WANDS 中。
- 欄位對應到 corpus 契約的方式見 [CONTRACTS §2](CONTRACTS.md#2-資料契約)。
