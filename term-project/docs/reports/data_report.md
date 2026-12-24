# WANDS schema 探查報告（T01-01）

> 探查日期：2026-12-11；資料版本：WANDS `3b74dcf4ba29ab8ff3e6a50b5b09fc627cb882b5`（來源與授權見 [DATA.md](../specs/DATA.md)）。
> 重跑方式：在 `term-project/` 下執行 `uv run python src/main.py data inspect`，完整數字寫入 `output/data/schema_inspect.md`（不進版控）。程式為 `src/qe_ir/data/wands.py`。
> 讀法比照官方 `read_dataset.ipynb`：`pandas.read_csv(path, sep="\t")`。

## 結論

- 三個檔案都是真資料，列數、欄位與官方 README 一致；`query_class` 存在。
- corpus 需要的五個欄位（name、class、category、description、features）都存在，意義與 DATA.md 預期相同，**不需要修改 CONTRACTS**。
- 與預期的差異都只是寫法或細節：欄名 `category hierarchy` 中間是空格、分類層之間用 ` / ` 分隔、`product_class` 可能有多個值。這些影響 T01-02 與 D-10 的實作細節，詳見下方「對後續 task 的影響」。
- 有兩項會影響 qrels 與評估，需要做決策（見「待決事項」）：(query, product) 有重複標註，其中 14 組標註互相矛盾；query 366 沒有任何 Exact 或 Partial 標註。

## 1. 檔案層級

| 檔案 | Git LFS 指標檔 | 位元組 | 分隔符號 | 編碼 | BOM | 換行 | 實體行數（含 header） |
|---|---|---|---|---|---|---|---|
| product.csv | 否 | 90,621,131 | tab | UTF-8（含非 ASCII） | 無 | LF | 42,995 |
| query.csv | 否 | 19,942 | tab | UTF-8（含非 ASCII） | 無 | LF | 481 |
| label.csv | 否 | 5,736,234 | tab | ASCII | 無 | LF | 233,449 |

三個檔案的 git blob SHA 與 WANDS `main`（`3b74dcf`）上 `dataset/` 的檔案相同。實體行數等於資料列數加 1，因此沒有跨行的引號欄位。

## 2. 列數與欄位

| 檔案 | 列數（預期） | 實際欄位（依檔案順序） | 與 DATA.md 比對 |
|---|---|---|---|
| product.csv | 42,994（42,994） | product_id, product_name, product_class, **`category hierarchy`**, product_description, product_features, rating_count, average_rating, review_count | 欄名 `category hierarchy` 中間是**空格**，DATA.md 寫的是 `category_hierarchy`；其餘一致 |
| query.csv | 480（480） | query_id, query, query_class | 一致；`query_class` 存在 |
| label.csv | 233,448（233,448） | id, query_id, product_id, label | 一致 |

型別：所有 id 都是整數；`rating_count`、`average_rating`、`review_count` 為浮點數（因為有缺值）。`query_id` 範圍是 0～487，共 480 個，**中間有缺號**；`product_id` 範圍是 0～42993，連續。

## 3. 缺值

| 欄位 | 缺值數 | 比例 |
|---|---|---|
| product_class | 2,852 | 6.6% |
| category hierarchy | 1,556 | 3.6% |
| product_description | 6,008 | 14.0% |
| rating_count／average_rating／review_count | 9,452（三欄同時缺） | 22.0% |
| query_class | 6（qid 197、207、218、219、222、224） | 1.3% |
| 其餘欄位 | 0 | — |

以 `keep_default_na=False` 重讀，空字串數與上表完全相同，可見沒有 `NA`、`null` 之類的字串被 pandas 誤判為缺值。

## 4. 文字欄位的格式

**大小寫與斷詞**：`product_name`、`product_description`、`product_features`、`query` **全部是小寫**，而且已經預先斷詞，標點前後都有空白（例：`anjuan 31 '' armless sofa bed`、`100 % brand new`）。`product_class` 與 `category hierarchy` 則保留大小寫（例：`Bar Stools`）。query 中有錯字（例：`desk for kids tjat ate 10 year old`）。

**HTML 與特殊字元**：五個文字欄位與 query 都沒有 HTML 標籤、HTML entity、控制字元、欄位內換行，也沒有頭尾空白。非 ASCII 字元主要是 `é`（`Décor`）、`×` 這類字元，數量：name 918、class 756、category 5,724、description 6,882、features 2,784 列。

**`category hierarchy`**：層與層之間以 ` / `（**前後有空白**）分隔。有 16 個層名本身含有不帶空白的 `/`（`A/V Component Shelving`、`Glass Shelf A/V Component Shelving`、`Clips/Clamps`），因此要以 ` / ` 切分。深度分布：1 層 103、2 層 1,720、3 層 16,297、4 層 16,256、5 層 6,453、6 層 609。第一層最多的是 Furniture（16,039）。

**`product_class`**：共 860 種；有 2,247 列含**多個類別，以 `|` 分隔**（例：`Sofas|Sectionals`）。480 個 query 中有 468 個的 `query_class` 也出現在 `product_class` 中。

**`product_features`**：

- pair 之間以 `|` 分隔；每列 1～403 個 pair，中位數 55；共 2,434,192 個 pair、8,389 種 attribute。
- attribute 與 value 之間以 `:` 分隔，但有兩種寫法：數值型多為 `attr:value`（495,820 個，例 `overallproductweight:37`），類別型多為 `attr : value`（1,936,748 個，例 `upholsterycolor : navy`）。
- attribute 名稱為小寫，單字之間沒有空格（例：`overallwidth-sidetoside`、`supplierintendedandapproveduse`）。
- 1,126,450 個 pair（46%）的值為 `yes` 或 `no`（例：`nailheadtrim : no`）。
- 50,491 個 pair 的 attribute 為空（例：` : no`）；5,111 個 pair 的 value 為空。
- 2,155 個 pair 含多個 `:`（例：`timedisplay : analog : numerical`）；10 個 pair（分布在 4 列）沒有 `:`，是保固說明文字內的 `|` 造成的斷裂。

範例（隨機抽樣 seed 0；完整內容見重跑輸出）：

| 欄位 | 範例 |
|---|---|
| product_name | `shinkle bar & counter stool` |
| product_class | `Bar Stools` |
| category hierarchy | `Furniture / Kitchen & Dining Furniture / Bar Furniture / Bar Stools & Counter Stools / All Bar Stools & Counter Stools / Bar (28"-33") Bar Stools & Counter Stools` |
| product_description | `this shinkle dowel stool is a modern-looking comfortable counter and bar stool design . the seat is ...` |
| product_features | `dssecondaryproductstyle : mid-century modern\|seatheight-floortoseat:29\|...\|stackable : no\|swivel : no\|...` |

其他：有 417 個 `product_name` 重複，`product_id` 不同。

## 5. 標註的一致性

| 檢查 | 結果 |
|---|---|
| `product_id` 唯一 | ✅ |
| `query_id` 唯一 | ✅ |
| label 的 `id` 唯一 | ✅ |
| label 的 `product_id` 都在 product.csv 中 | ✅（0 筆不在） |
| label 的 `query_id` 都在 query.csv 中 | ✅ |
| 每個 query 都有標註 | ✅ |
| label 值只有 Exact／Partial／Irrelevant | ✅ |
| (query, product) 無重複 | ❌ 1,467 組重複（3,042 列，分布在 121 個 query）；每組出現 2 次的有 1,390 組、3 次 49 組、4 次 25 組、5 次 3 組。其中 1,453 組標註相同，**14 組標註互相矛盾** |
| 每個 query 至少一個 Exact 或 Partial | ❌ **query 366（`drudge report`）只有 1 筆 Irrelevant** |
| 沒被標註的商品 | 8 個（product_id 237、7278、9850、12183、12189、19535、19545、41950） |

標註互相矛盾的 14 組 (query_id, product_id)，依 label `id` 排序：(0, 31306) Irrelevant/Partial；(12, 34349) Exact/Partial/Partial；(24, 696) Exact/Partial；(89, 24413) Exact/Partial；(106, 1990) Partial/Irrelevant；(243, 5766) Exact/Partial；(246, 38402) Partial/Irrelevant；(258, 2076) Exact/Partial；(293, 19210) Partial/Exact；(313, 602) Partial/Irrelevant/Irrelevant；(327, 22268) Exact/Partial；(421, 29138) Exact/Partial；(425, 40107) Partial/Exact；(444, 15033) Partial/Irrelevant。

**label 分布**：Partial 146,633（62.8%）、Irrelevant 61,201（26.2%）、Exact 25,614（11.0%）。

**每個 query**：標註數最少 1、中位數 216.5、平均 486.35、最多 4,329；相關數（Exact + Partial）最少 0、中位數 173、平均 358.85、最多 3,495。101 個 query 沒有任何 Exact。標註數最少的 query：366（1 筆）；179、348、462、465（各 2 筆）。

**query 長度**（以空白切分）：1～10 詞，中位數 3、平均 3.38。

## 6. 授權

`dataset/LICENSE` 為 **MIT License**，`Copyright (c) 2021 ecir2022`，與 GitHub 偵測的 SPDX `MIT` 一致。

## 對後續 task 的影響

| 項目 | 影響的 task | 說明 |
|---|---|---|
| 欄名 `category hierarchy` 中間是空格 | T01-02 | corpus builder 讀取時要用實際欄名，對應到 corpus 的 `category` |
| ` / ` 分層；層名內含 `/` | T01-02、D-10 | CONTRACTS §2 要求保留原始字串，不需要改；`analyze()` 處理 `/` 時要考慮 `A/V` 這類層名 |
| `product_class` 以 `\|` 表示多個類別 | T01-02、D-10 | 仍可存成一個字串；`analyze()` 需要把 `\|` 當成分隔 |
| features 的格式（`\|`、`:` 的兩種寫法、attribute 名稱黏在一起、46% 是 yes/no） | T01-02、D-10 | 串接進 `contents` 時，`attr : no` 會讓 attribute 名稱成為可比對的詞，可能造成假的命中。是否保留 attribute 名稱或 yes/no 的 pair，由 T01-02／D-10 決定 |
| 文字已轉小寫、預先斷詞 | D-10 | `analyze()` 仍要轉小寫，因為 class 與 category 保留大小寫 |
| 缺值 | T01-02 | 依 CONTRACTS §2 以空字串表示 |
| query 中有錯字 | T07-02（B） | 屬於分析時的觀察，不修正 |
| `query_id` 有缺號 | T01-03 | qid 直接使用原始 `query_id`，不要重新編號 |

## 待決事項的處理（T01-03、T01-04；2026-12-15）

兩項都以 config 預設值處理（D-23；預設值，可在 config 修改），不需改程式：

1. **重複與互相矛盾的標註**：`[data] qrels_dedup = "max"`，同一 (qid, docid) 取最高 grade（另可選 `last`、`majority`）。結果見下節。
2. **query 366 沒有相關文件**：qrels 照實輸出（一列 grade 0）；T01-04 驗證器只警告、不失敗。

## 7. 處理結果（T01-02～T01-04；2026-12-15）

> 重跑：`uv run python src/main.py data build`、`data validate`、`data stats`（在 `term-project/` 下）。規則見 [plans/.done.T01-data.md](../../plans/.done.T01-data.md) 與 DECISIONS 2026-12-15 的 D-09、D-23。設定為 `config.toml` 預設值。

**輸出**（`output/processed/wands/`）：

| 檔案 | 列數 | 大小 |
|---|---|---|
| `queries.tsv` | 480 個 query（不含 header） | 19,928 bytes |
| `corpus.jsonl` | 42,994 篇文件 | 146,304,796 bytes |
| `qrels.tsv` | 231,873 筆 | 3,125,309 bytes |

**qrels**：去重前 233,448 筆，去重後 231,873 筆（1,467 組重複，其中 14 組標註互相矛盾，依 `max` 取最高 grade；例：(0, 31306) Irrelevant/Partial → 1、(12, 34349) Exact/Partial/Partial → 2、(313, 602) Partial/Irrelevant/Irrelevant → 1）。去重後 grade 分布：2 = 25,479、1 = 145,675、0 = 60,719。

**features 篩選**（D-09）：

| 類別 | pair 數 | 處理 |
|---|---|---|
| 全部 | 2,434,192 | — |
| value 為 `no` | 753,914 | 丟掉（其中 32,701 個 attribute 為空，例 ` : no`） |
| 空 attribute、value 為 `yes` | 8,961 | 丟掉 |
| **丟掉合計** | **762,875**（31.3%） | |
| value 為 `yes` | 363,512 | 只留 attribute |
| 其他 attribute + value | 1,294,611 | 原文保留 |
| 空 attribute、其他 value | 8,073 | 原文保留（例 `: red`） |
| attribute 非空、空 value | 4,355 | 原文保留（例 `caltb116compliant :`） |
| attribute 與 value 皆空（` : `） | 756 | 原文保留為 `:`，`analyze()` 不產生任何詞 |
| 沒有 `:` | 10 | 原文保留 |

篩選後沒有任何文件的 features 變成空字串。T01-01 以 regex ` : (yes|no)$` 數出 1,126,450 個 yes/no pair，比本表的 yes/no（1,126,387）多 63 個：差在多個冒號的 pair（例 `a : b : no`），依規則 value 是第一個 `:` 之後的全部（`b : no`），因此不算 no、原文保留。

**CSV 引號**：原始檔有以 `"..."` 包住、內含 `""` 的欄位（214 篇文件的 `category hierarchy`，例 `Bar (28""-33"")`；3 個 query：208、285、391）。讀取沿用官方 notebook 的 CSV 引號處理，輸出為還原後的原文（例 query 391 → `writing desk 48"`）。`queries.tsv` 不再加引號，讀取時直接以 tab 切分，不要再做 CSV 引號處理。

**驗證器**（`data validate`）：0 FAIL、1 WARN。

- WARN：`qrels: 每個 query 至少一個 grade ≥ 1 的文件：qid 366（drudge report）`
- 評估用擴展檔的 qid 檢查略過（`output/expansions/` 尚不存在）。

**統計**（`data stats` → `output/data/data_stats.csv`，欄位 `statistic,value,count`；長度以 `analyze()` 計算，`analyzer_ver` = `a2-e6fa669f1b33`，T02-01）：query 長度、每個 query 的相關文件數（grade ≥ 1）、五個欄位與 contents 的長度分布。圖表在撰寫報告時以這份 CSV 製作。平均長度：query 3.25、name 6.40、class 2.15、category 8.16、description 40.63、features 96.37、contents 153.72（`analyzer_ver` 改變時重跑 `data stats` 並更新本段）。

## 待決事項（T01-01 當時記錄；處理方式見上方「待決事項的處理」）

1. **重複與互相矛盾的標註**：T01-03 的 qrels「僅機械式轉檔」，但 TREC qrels 的同一 (qid, docid) 只能有一個 grade。需要決定去重規則，例如取最高 grade、取 label `id` 最大的那筆，或多數決。這屬於評估協議，與 D-23 一起由成員 B 確認。
2. **query 366 沒有相關文件**：T01-04 的驗證器要求每個 query 至少一個相關文件，在 WANDS 上會失敗。需要決定保留（所有系統的 nDCG 都是 0，不影響比較，但會拉低平均）還是排除（評估用 479 個 query，報告需說明）。這屬於評估協議，由成員 B 決定，並同步修改 T01-04 的驗證規則。
