# T01 資料處理（成員 A）

> T01-01 已完成，結果見 [docs/data_report.md](../docs/data_report.md) 與 [docs/DATA.md](../docs/DATA.md)，不重複說明。
> 任務與 DoD 見 [TASKS_A](../docs/TASKS_A.md)；輸出格式見 [CONTRACTS §2](../docs/CONTRACTS.md#2-資料契約)；決策見 DECISIONS 2026-12-15 的 D-09、D-23、D-31。
> 程式全部在 `src/qe_ir/data.py`（CONTRACTS §1 的負責人表），測試在 `src/qe_ir/data.test.py`。

## 共通設計

- **讀取**：沿用 T01-01 的 `pandas.read_csv(sep="\t")`，但一律 `dtype=str, keep_default_na=False`：id 保持原始字串、缺值即空字串，不經過 int／float／NaN。
- **qid、docid 一律字串**；不排序成整數、不重新編號、不假設連續。
- **子命令**（CONTRACTS §1.3 的 `data`）：`data build [--only queries|corpus|qrels]`、`data validate`、`data stats`。路徑預設取自 config，另有 `--raw-dir`、`--out-dir` 覆寫，供 fixture 端對端測試與手動驗證。
- **輸出**：`[data] processed_dir`（`output/processed/wands/`）下的 `corpus.jsonl`、`queries.tsv`、`qrels.tsv`，格式依 CONTRACTS §2；不產生其他檔案。`build` 結束時在終端印出各項計數（文件數、query 數、qrels 去重前後、丟掉的 features pair 數），真實資料上的數字之後寫進 `docs/data_report.md`。
- **新增 config 鍵**（全部在 `[data]`，同步登記 `config.py` 的 `SCHEMA`）：

| 鍵 | 預設 | 用途 |
|---|---|---|
| `features_drop_values` | `["no"]` | 值等於其中之一的 pair 整個丟掉 |
| `features_attr_only_values` | `["yes"]` | 值等於其中之一的 pair 只保留 attribute；兩個清單都設 `[]` = 不篩選 |
| `qrels_dedup` | `"max"` | 預設值，可在 config 修改：`max`／`last`／`majority` |

## 1. T01-03 queries.tsv（先做：B 跑 LLM 生成需要）

- **做什麼**：`query.csv` → `queries.tsv`，header `qid\tquery\tquery_class`；列序同原始檔；`query_class` 缺值輸出空字串。
- **關鍵決定**：query 原文照抄，不做任何正規化（交給 `analyze()`）；欄位內含 tab 或換行時 raise（WANDS 實際沒有，屬防呆）。
- **DoD 驗證**：fixture 端對端輸出與 `fixtures/processed/queries.tsv` 逐位元組相同；單元測試涵蓋 qid 不連續（0、3、7、12）、`query_class` 缺值。WANDS 上 480 列。

## 2. T01-02 corpus

- **做什麼**：`product.csv` → `corpus.jsonl`，key 順序 `id, name, class, category, description, features, contents`；列序同原始檔；`ensure_ascii=False`。
- **欄位對應**：`product_id`→id、`product_name`→name、`product_class`→class、`category hierarchy`（實際欄名，中間是空格）→category、`product_description`→description、`product_features`→features。rating 三欄不進 corpus。
- **保留原文**：name、class、category、description 原字串照抄。
  - **class 多值**：保留原始字串（例 `Sofas|Sectionals`），全部的值都在，`|` 由 `analyze()` 當分隔。
  - **category**：存原始字串（CONTRACTS §2）。另提供 `category_levels(s)` 以 ` / ` 切分層級（`A/V Component Shelving` 不切開），給 T01-04 統計與日後 demo 使用；corpus 本身不切。
- **features 規則**（`filter_features(s, cfg) -> (str, 計數)`）：
  1. 以 `|` 切成 pair；以**第一個** `:` 切 attribute／value，兩邊各自去頭尾空白 → `attr:value` 與 `attr : value` 解析結果相同。
  2. 多個冒號：attribute = 第一個 `:` 之前，value = 其餘全部（`timedisplay : analog : numerical` → value `analog : numerical`，不是 yes/no → 保留）。
  3. value ∈ drop 清單 → 丟掉整個 pair（含空 attribute，例 ` : no`）。
  4. value ∈ attr-only 清單 → 輸出 attribute（去空白）；attribute 為空時整個丟掉。
  5. 其他 pair → **保留該 pair 的原始文字**（不改寫冒號寫法，只去頭尾空白）；空 attribute（` : red`）與空 value（`width :`）也照此保留，不另特判。
  6. 沒有 `:` 的 pair（WANDS 10 個，保固文字被 `|` 切斷）→ 原文保留。
  7. 保留下來的片段以 `|` 接回；全部被丟掉時為空字串。
  8. 回傳丟掉的 pair 數與只留 attribute 的 pair 數，供 `build` 印出。
- **contents**：五個欄位依 `api.FIELDS` 順序以 `\n` 串接（features 為篩選後的版本）。
- **DoD 驗證**：fixture 端對端與 `fixtures/processed/corpus.jsonl` 逐位元組相同；`filter_features` 逐條規則的單元測試（含兩種冒號、多冒號、空 attribute 搭配 yes／no／其他、空 value、無冒號、清單設為 `[]` 時原樣輸出）；`category_levels` 測試；id 唯一。WANDS 上 42,994 列。

## 3. T01-03 qrels

- **做什麼**：`label.csv` → `qrels.tsv`，每列 `qid 0 docid grade`；grade 由 `[eval] grade_map` 機械式映射，未知 label → raise。
- **去重**（`qrels_dedup`）：同一 (qid, docid) 多筆時，`max` 取最高 grade（預設）；`last` 取 label `id` 最大的那筆；`majority` 取出現最多的 grade，平手取最高。
- **沒有相關文件的 query**（query 366）：照實輸出（只有一列 grade 0）。
- **排序**：qid 依 queries.tsv 的順序，同一 qid 內 docid 以字串升冪（與現有 fixture 相同）。label 的 qid 不在 query.csv 時 raise。
- **DoD 驗證**：fixture 端對端與 `fixtures/processed/qrels.tsv` 相同；(0, 12) 三種規則皆為 1；(3, 56) 在 `max`／`majority` 為 2、`last` 為 1；另以合成資料測 `majority` 的多數與平手；替換 `grade_map` 後輸出隨之改變。WANDS 上去重前 233,448 筆、預期去重後 231,873 筆（1,467 組重複 / 3,042 列）。

## 4. T01-04 資料驗證與統計

- **`data validate`**：逐項輸出 PASS／WARN／FAIL；有 FAIL 時 exit code 1。
  - FAIL：corpus id 重複、欄位缺漏或非字串、`contents` ≠ 五欄串接；query id 重複、query 文字為空；qrels (qid, docid) 重複、docid ∉ corpus、qid ∉ queries、grade ∉ `grade_map` 的值；`[qe] expansion_dir` 下評估用 expansion 檔的 qid 為 null 或 ∉ queries（目錄不存在則略過並註明）。
  - WARN：query 沒有任何 grade ≥ `[eval] binary_threshold` 的文件（query 366）；query 沒有任何 qrels；五個欄位全空的文件。
- **`data stats`**：以 `analyze()` 計算長度（不自行斷詞）；把 query 長度分布、每個 query 的相關文件數、各欄位長度分布寫成 CSV（`<output_dir>/data/data_stats.csv`，與 `inspect` 的輸出同目錄）。**不畫圖、不新增依賴**；統計圖在寫報告時再做。
- **DoD 驗證**：fixture 正例通過；反例各一（重複 id、docid 不在 corpus、expansion qid 為 null、無相關 query 只 WARN 不 FAIL）；fixture 上 `data stats` 可產出 CSV；WANDS 上 validate 無 FAIL。

## fixture 需要的修改（實作階段做；刻意修改，不是照程式輸出改）

依 features 規則手推，只動 `processed/corpus.jsonl` 的 features 與 contents（queries、qrels 不變）：

| id | features（修改後） |
|---|---|
| 3 | `color : red\|overallwidth-sidetoside:84\|upholsterymaterial : velvet\|removablecushions` |
| 7 | `overallheight-toptobottom:24\|material : wood\|cablemanagement` |
| 12 | `color : grey\|seatingcapacity:5\|reversible` |
| 21、100 | `fillmaterial : polyester\|removablecover` |
| 30 | `timedisplay : analog : numerical\|clockfacediameter:18` |
| 41 | `seatingcapacity:1\|design : sofa bed` |
| 10、25、56 | 不變 |

連帶影響（已用 stub 試算）：
- **`fixtures/README.md` 手算案例**：不受影響（用 `hand/corpus.jsonl`）。文件表需補一句 features 的處理結果；「processed 由 raw 機械式轉出」改為「依 D-09 規則轉出」。
- **stub 契約測試**：參考值由 stub 即時計算，不受影響。`test_bm25f_length_normalization_matters` 仍成立（bm25：25 = 3.4680 > 3 = 3.4658；bm25f_a／b 仍是 3 第一），但 bm25 的差距變很小。
- **`testing.test.py::test_corpus_contract`**：目前斷言 features == 原始值，必須修改：其他四欄仍比對原始值；features 改為性質檢查（每個片段是原始 pair 或 yes-pair 的 attribute、不含值為 no 的 pair）。
- **`docs/API.md` 範例分數**（`red sofa` 的 3.489065 等）與 **`fixtures/runs/*.trec`**（stub 產生的假 run）會過時 → 以 stub 重新產生並更新。

## Checklist（每項 1～多個 commit）

- [x] config 新鍵 + `SCHEMA` + config 測試
- [x] T01-03 queries writer + 測試
- [x] fixture 修改（corpus.jsonl、README、`testing.test.py`、API.md 範例、假 run）
- [x] T01-02 corpus builder + features 規則 + 測試
- [x] T01-03 qrels writer + 去重 + 測試
- [x] T01-04 validator + stats（CSV）+ 測試
- [x] WANDS 實跑；數字寫進 `docs/data_report.md`，DATA.md「已知的資料問題」更新處理方式

## 實作紀錄（與計畫的差異）

- **CSV 引號**：WANDS 有以 `"..."` 包住的欄位（214 個 category、3 個 query），計畫只寫「沿用 `read_csv(sep="\t")`」。實作保留 pandas 預設的引號處理（與官方 notebook 一致），不改用 `QUOTE_NONE`，否則引號會殘留在 corpus 中；以單元測試（query 391）涵蓋，結果記於 data_report §7。不需彌補。
- **fixture 假 run 的 meta**：重新產生時 `created_at` 固定為 2026-12-15（原為 2026-12-11），config 快照含新的 `[data]` 鍵；分數改變、名次不變。

