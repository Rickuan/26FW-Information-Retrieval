# Fixtures（T00-02；CONTRACTS §7）

所有模組都要能只靠這裡的資料與 stub 引擎（`qe_ir.engine.stub`）完成開發與測試。路徑一律透過 `qe_ir.core.testing.fixture_path(...)` 取得（根目錄取自 `config.toml` 的 `[paths] fixtures_dir`）。fixture 的格式與涵蓋範圍由 `src/qe_ir/core/testing.test.py` 檢查。

| 路徑 | 內容 | 給誰用 |
|---|---|---|
| `raw/product.csv`、`raw/query.csv`、`raw/label.csv` | 原始格式，與 `dataset/raw/` 完全相同：tab 分隔、UTF-8、欄名一致（含 `category hierarchy` 中間的空格） | T01-02、T01-03 的 loader 測試 |
| `processed/corpus.jsonl`、`processed/queries.tsv`、`processed/qrels.tsv` | 處理後格式，符合 CONTRACTS §2；由 `raw/` 依 D-09 規則轉出（`data build` 的端對端測試逐位元組比對） | 引擎、QE、評估的測試 |
| `expansions/{rocchio,rm3,llm}__fixture.jsonl` | 假 expansion，符合 CONTRACTS §3 | QE composer、demo、分析 |
| `llm/mock_responses.json` | Mock LLM client 的固定回應（query → 原始輸出） | T05-01、T05-03、demo |
| `runs/fixture__bm25__none__base.*`、`runs/fixture__bm25__rocchio__lam05.*` | 假 run 檔與 meta，由 stub 引擎產生 | 評估、分析、實驗登錄表 |
| `hand/corpus.jsonl`、`hand/cases.json` | 極小手算案例：2 篇文件、1 個詞 | 驗證 stub 的公式 |

## 10 篇文件

name、description、features 都是已斷詞的小寫文字（標點前後有空白）；class、category 保留大小寫，與 WANDS 相同（`docs/reports/data_report.md` §4）。

`processed/corpus.jsonl` 的 features 依 D-09 篩選（DECISIONS 2026-12-15）：值為 `no` 的 pair 整個丟掉、值為 `yes` 的 pair 只留 attribute、其他 pair 保留原文，以 `|` 接回；其餘四個欄位與 `raw/` 完全相同。例：doc 3 `reclining : no` 被丟掉、`removablecushions : yes` → `removablecushions`；doc 30 的 ` : no`、`batteriesincluded : no` 被丟掉，`timedisplay : analog : numerical` 保留原文。全部 27 個 pair 中丟掉 4 個、5 個只留 attribute。

| id | name | 涵蓋的特殊情況 |
|---|---|---|
| 3 | red velvet sofa | class 有多個值 `Sofas\|Sectionals`；features 同時有 `attr : value`、`attr:value`（`overallwidth-sidetoside:84`）與 yes/no |
| 7 | walnut tv stand for tvs up to 65 '' | 分類層名含 `/`：`Furniture / Living Room Furniture / A/V Component Shelving`（要以 ` / ` 切分）；預先斷詞的 `65 ''` |
| 10 | blue accent chair | **缺值**：class、category、description、三個 rating 欄都是空的 |
| 12 | grey sectional sofa | **極長的 description**（83 個詞，以空白切分；其他文件為 0～13 個詞），讓 BM25 與 BM25F 的長度正規化有實際作用 |
| 21 | throw pillow | 與 100 **內容完全相同**（WANDS 有 417 個重複的 product_name）→ 測試同分時 docid 以字串升冪排列（`"100"` < `"21"`） |
| 25 | sofa | **極短的文件**（name 只有 1 個詞、description 空白）；`red sofa` 在 `bm25` 排第一，在 `bm25f_*` 輸給 doc 3 |
| 30 | farmhouse wall clock | features 有**空 attribute**（` : no`）與**多個冒號**（`timedisplay : analog : numerical`） |
| 41 | anjuan 31 '' armless sofa bed | class 有多個值 `Sofas\|Futons`；category 缺值；description 含 `100 %`、` , ` 等預先斷詞的標點 |
| 56 | mid-century tv console | description 缺值；features 只有 `attr : value` 與數值型 `attr:value` |
| 100 | throw pillow | 與 21 相同（見上） |

**4 個 query**，qid 不連續（0、3、7、12）：`red sofa`（Sofas）、`tv stand`（TV Stands）、`accent pillow`（Accent Pillows）、`wall clock`（query_class **缺值**）。

**標註**（`raw/label.csv`）：每個 query 都有 Exact，也有 Irrelevant。另含兩組重複的 (query, product) 標註，給 T01-03 的去重規則測試用：

- (0, 12)：Partial、Partial（一致）
- (3, 56)：Exact、Partial（**互相矛盾**）

`processed/qrels.tsv` 對 (3, 56) 取最高 grade（2），即 `[data] qrels_dedup` 的預設值 `max`（D-23；預設值，可在 config 修改）。`last` 會得到 1、`majority` 平手取最高得到 2，由 `data.test.py` 檢查；預設值改變時這一列要跟著修改。grade 依 `config.toml` 的 `[eval] grade_map`（Exact 2、Partial 1、Irrelevant 0）。

## 假 expansion 與假 run

- `orig` 為 `analyze(query)` 的 tf 正規化；`expansion` 中，Rocchio／RM3 是手寫的詞分布，詞全部取自 fixture 索引的詞彙表（與真實 Rocchio／RM3 取自 `doc_vector` 一致，不經過 `analyze()`）；LLM 則為 `analyze(raw)` 的 tf。權重皆正規化為總和 1，並以 6 位小數寫出（因此總和可能有 1e-6 量級的捨入誤差）。
- `meta.analyzer_ver` 是產生時的 analyzer 版本。`analyzer_ver` 改變後（CONTRACTS §3 視為失效），在 `term-project/` 下重新產生：

  ```
  uv run python -c "import sys; sys.path.insert(0, 'src'); from qe_ir.core.testing import regenerate_fixture_expansions as r; r(write=True)"
  ```

  重產時 `orig` 由 query、LLM 由 `raw` 各呼叫一次 `analyze()`；Rocchio／RM3 只保留仍在 fixture 詞彙表中的詞並重新正規化（不重新分析，因為 `analyze()` 不冪等）。`testing.test.py` 會檢查檔案等於重產的結果，忘了重產時測試失敗。
- `runs/` 是 stub 以 `bm25` 跑出的結果（T02-01 之前的簡易 analyzer）：`base` 為原始 query，`rocchio__lam05` 為 `0.5·orig + 0.5·expansion`。它們只是格式正確的假檔，**不是**正式引擎的參考答案（參考答案一律由 stub 即時計算），也是評估工具的固定輸入，因此 `analyzer_ver` 改變時**不重產**。

## 極小手算案例

語料 `hand/corpus.jsonl` 的兩篇文件，文字已斷好詞，測試時以空白斷詞（`str.split`），因此結果不受 `analyze()` 版本影響。固定值依 CONTRACTS §6：k1 = 1.2、b = 0.75，欄位權重 name 3、class 2、category 2、features 1、description 1。

| 欄位 | h1 | h2 |
|---|---|---|
| name | red sofa（2） | blue chair（2） |
| class | couch（1） | seating（1） |
| category | furniture（1） | furniture（1） |
| description | （0） | comfortable wooden chair（3） |
| features | color red（2） | （0） |
| contents 長度 | 6 | 7 |

query 一律為 `{"red": 1}`，只有 h1 含 red，所以結果只有 h1。

**共同的統計量**：N = 2；df(red) = 1（取自 contents，D-13）。

- BM25 類 idf（D-13，Lucene 版）：ln(1 + (2 − 1 + 0.5) / (1 + 0.5)) = ln(1 + 1) = **ln 2** ≈ 0.693147
- contents 平均長度 = (6 + 7) / 2 = 6.5
- 各欄位平均長度：name (2+2)/2 = 2；features (2+0)/2 = 1；description (0+3)/2 = 1.5

**案例 A：`bm25`**。h1 在 contents 中 tf(red) = 2、len = 6。

- 長度正規化：1 − 0.75 + 0.75 · 6/6.5 = 0.25 + 0.692308 = 0.942308 = 49/52
- tf · (k1+1) / (tf + k1 · norm) = 2 · 2.2 / (2 + 1.2 · 49/52) = 4.4 / (40.7/13) = 52/37 ≈ 1.405405
- score = ln 2 · 52/37 ≈ **0.974153**

**案例 B1：`bm25f_a`**。red 出現在 name（tf 1、len 2、avglen 2）與 features（tf 1、len 2、avglen 1）。

- name：norm = 1 − 0.75 + 0.75 · 2/2 = 1；w · tf / norm = 3 · 1 / 1 = 3
- features：norm = 0.25 + 0.75 · 2/1 = 1.75；w · tf / norm = 1 · 1 / 1.75 = 4/7
- tf̃ = 3 + 4/7 = 25/7
- term_score = idf · tf̃ / (k1 + tf̃) = ln 2 · (25/7) / (1.2 + 25/7) = ln 2 · 25/33.4 ≈ **0.518823**

**案例 B2：`bm25f_b`**。同樣兩個欄位，各自算 BM25 再乘欄位權重。

- name：tf (k1+1) / (tf + k1 · norm) = 2.2 / (1 + 1.2 · 1) = 1；乘 w = 3 → 3
- features：2.2 / (1 + 1.2 · 1.75) = 2.2/3.1 = 22/31；乘 w = 1 → 22/31
- 合計 3 + 22/31 = 115/31；score = ln 2 · 115/31 ≈ **2.571352**

**案例 C：`vsm`**（D-13：文件端 ltc，query 端乘 idf；idf = log10(N/df)）。

- h1 的 contents 詞：red（tf 2、df 1）、sofa、couch、color（tf 1、df 1）、furniture（tf 1、df 2）
- idf：red、sofa、couch、color 為 log10(2/1) = log10 2 ≈ 0.301030；furniture 為 log10(2/2) = 0
- 文件權重 (1 + log10 tf) · idf：red = (1 + log10 2) · log10 2；sofa、couch、color 各為 log10 2；furniture 為 0
- ‖d‖ = log10 2 · sqrt((1 + log10 2)² + 3) = log10 2 · sqrt(1.692679 + 3) ≈ log10 2 · 2.166259
- term_score = idf(red) · (1 + log10 2) · log10 2 / ‖d‖ = log10 2 · (1 + log10 2) / sqrt((1 + log10 2)² + 3) ≈ 0.301030 · 1.301030 / 2.166259 ≈ **0.180795**

預期值（完整精度）寫在 `hand/cases.json`，由 `src/qe_ir/engine/stub.test.py` 檢查（誤差 ≤ 1e-6）。
