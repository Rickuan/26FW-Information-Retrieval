# term-project：WANDS 商品搜尋上的 Query Expansion

在 WANDS 上以自寫 BM25 為 baseline，比較 Rocchio、RM3、LLM-QE，並比較 TF-IDF VSM 與兩種 BM25F。專案全貌見 [docs/OVERVIEW.md](docs/OVERVIEW.md)，規格見 [docs/specs/CONTRACTS.md](docs/specs/CONTRACTS.md)，開發規則見 [AGENTS.md](AGENTS.md)。

> 狀態：資料處理（T01）與排序引擎 T02-01～T02-07 已完成；正式引擎支援四個 model（vsm、bm25、bm25f_a、bm25f_b）與 `explain`。各子命令的實作進度見 `uv run python src/main.py --help` 與 [docs/specs/TASKS_A.md](docs/specs/TASKS_A.md)、[docs/specs/TASKS_B.md](docs/specs/TASKS_B.md)。

## 快速開始

從零開始依序執行即可得到 BM25 baseline run。所有指令都在 `term-project/` 下執行；輸出全部在 `output/`（不進版控）。

### 1. 環境需求與安裝

- Python ≥ 3.12、[uv](https://docs.astral.sh/uv/)；記憶體建議 ≥ 8 GB（建索引峰值約 0.75 GB），磁碟 ≥ 5 GB。
- 選配的 Pyserini 驗證另需 JDK 21（第 7 步）。

```sh
uv sync                                  # core + dev（含 ranx）+ web（streamlit、openai）→ .venv/
uv run python src/main.py env            # 環境檢查：每項 PASS／WARN／FAIL
```

nltk 英文停用詞在第一次斷詞時自動下載；離線環境請先在有網路時執行 `uv run python -m nltk.downloader stopwords`（存到 `~/nltk_data/`）。

### 2. 下載 WANDS（commit `3b74dcf`）

來源與授權見 [docs/specs/DATA.md](docs/specs/DATA.md)。三個 CSV 放到 `dataset/raw/`，`LICENSE` 放到 `dataset/`（整個 `dataset/` 不進版控）：

```sh
mkdir -p dataset/raw
BASE=https://raw.githubusercontent.com/wayfair/WANDS/3b74dcf4ba29ab8ff3e6a50b5b09fc627cb882b5
for f in product query label; do curl -fL "$BASE/dataset/$f.csv" -o "dataset/raw/$f.csv"; done
curl -fL "$BASE/LICENSE" -o dataset/LICENSE
git hash-object dataset/raw/label.csv dataset/raw/product.csv dataset/raw/query.csv
# 應依序輸出：
# 2c09a0d7b1f77f6040deb5873b5a90b8ef1e3ae9
# a415f7295dc0d90b3163ef606da611a4e9ddeca8
# acb3c1f4cf1b775f494225afec79ec2163fc3e03
```

### 3. 資料處理：`data build`

```sh
uv run python src/main.py data build      # → output/processed/wands/queries.tsv、corpus.jsonl、qrels.tsv
uv run python src/main.py data validate   # 預期 0 FAIL、1 WARN（query 366 沒有相關文件）
```

WANDS 上應有 480 個 query、42,994 篇文件。

### 4. 建索引：`index build`

```sh
uv run python src/main.py index build     # → output/indexes/wands/<analyzer_ver>/（約 15 s、160 MB）
uv run python src/main.py index info      # 顯示 meta；確認 analyzer_ver 與目前設定一致
```

`<analyzer_ver>` 是 `[analyze]` 設定與斷詞規則的 hash（例 `a2-e6fa669f1b33`）；設定改變時重跑本步驟，舊索引不會被覆蓋。已存在時要重建請加 `--force`。

### 5. BM25 baseline run

```sh
uv run python src/main.py run --model bm25
# → output/runs/wands__bm25__none__base.trec 與 .meta.json；終端印出 480 個 query 的總時間與 p50／p95
for m in vsm bm25f_a bm25f_b; do uv run python src/main.py run --model $m; done
# → output/runs/wands__vsm__none__base.trec、wands__bm25f_a__none__w32211.trec、wands__bm25f_b__none__w32211.trec（各附 .meta.json）
```

run 名稱為 `{dataset}__{model}__none__{variant}`（CONTRACTS §4）：vsm、bm25 的 variant 為 `base`；bm25f_a、bm25f_b 為 `w32211`，即欄位權重 name 3、class 2、category 2、description 1、features 1（`config.toml` 的 `[rank.field_weights]`）。

程式中使用同一個索引：

```python
from qe_ir import api                    # 測試檔與 notebook 需先把 src/ 放進 sys.path（CONTRACTS §1.2）
engine = api.open_engine("index")        # 載入 output/indexes/wands/<analyzer_ver>/（約 0.3 s）
engine.search_text("wall clock", "bm25", k=10)
```

介面說明見 [docs/specs/API.md](docs/specs/API.md)。

### 6. 跑測試

```sh
for t in src/*.test.py src/qe_ir/*/*.test.py; do uv run python "$t" || break; done
```

測試只用 `fixtures/`，不需要第 2～5 步的資料。沒有安裝 verify 分組時，需要 Pyserini 的測試會顯示 skipped。

### 7. 選配：Pyserini 驗證與健全性檢查

需要 JDK 21（例：Ubuntu `sudo apt install openjdk-21-jdk-headless`）與 verify 分組（Pyserini 2.5，含 torch 等，`.venv` 約 6 GB）。`JAVA_HOME` 未設定時會由 PATH 上的 `java` 推得。

```sh
uv sync --group verify                                          # 之後請一律用 --group verify 同步，否則會被移除
uv run --group verify python src/main.py env --verify           # java、pyserini 應為 PASS
uv run --group verify python src/main.py verify pyserini        # → output/eval/verify/pyserini_compare.csv（約 30 s）
uv run python src/main.py verify sanity                         # → output/eval/verify/sanity.csv
```

`verify pyserini` 與 BM25 比對並標示是否達到 D-15 門檻（未達只標示，不當成失敗）；`verify sanity` 檢查 baseline run（第 5 步）的格式與指標，需要先有第 5 步的 run，Pyserini 部分沒有時顯示 SKIP。結果與差異來源記在 [docs/specs/DECISIONS.md](docs/specs/DECISIONS.md) 的 D-15、D-34。

## 重現：`reproduce`

一個指令從原始資料重跑到結果總表 [docs/reports/results.md](docs/reports/results.md)（T08-03）。**全程不呼叫 LLM API、不需要 API key，也不讀 demo 快取**（[CONTRACTS §9-7](docs/specs/CONTRACTS.md#9-技術注意事項)）。

**需要先準備：**

1. 環境：快速開始第 1 步（`uv sync`）。
2. WANDS 原始檔：快速開始第 2 步。`reproduce` 會以 `config.toml` 的 `[data] raw_blob_sha1` 核對三個 CSV（與 `git hash-object` 相同）。
3. LLM 正式快取：480 個 json，放到 `config.toml` 的 `[qe] llm_cache_dir`（預設 `output/cache/llm/`）。**快取的交接方式尚未定案**（D-05，見 [CONTRACTS §1.1](docs/specs/CONTRACTS.md#11-交接產物的版控)）；目前請向成員 B 取得後放到這個位置。

```sh
uv run python src/main.py reproduce --check   # 只做前置檢查：原始檔與 LLM 快取是否齊全（不到 1 秒）
uv run python src/main.py reproduce           # 完整流程，約 1.5～2 分鐘
```

依序執行：前置檢查 → `data build`＋`validate` → `index build` → 4 個排序模型 run → Rocchio、RM3 擴展檔（本機計算）與 LLM 擴展檔（只讀正式快取，等同 `qe llm-generate --postprocess-only`）→ 3 個 QE run（λ 取自 `[qe]`）→ `eval` → `rank-report results`。任何一步失敗就停止，並印出原因與修正方式；例如缺少快取時，會列出缺少的筆數與 config 中的快取位置。

- **跳過**：索引已存在且 corpus 相同時不重建；4 個排序模型 run 已存在且參數一致時不重跑（同 `run --grid`）。其餘步驟每次都重跑。
- **`--force`**：重建索引並重跑全部 run。注意：重建會刪除整個索引目錄，包括 `verify pyserini` 放在裡面的 Pyserini 索引。
- **產物**：`output/` 下的 processed 資料、索引、7 個 run、3 個擴展檔、`eval/`（`metrics.csv`、`per_query.csv`、`summary.md`、`tables/results.{csv,md}`），以及 `docs/reports/results.md`。
- **確認結果**：`git diff docs/reports/results.md` 應該沒有差異（總表不含 git hash 與時間戳，可逐位元組比對）。

## Web demo

輸入 query，並排比較各排序模型與 QE 方法的結果（Streamlit，D-29）。

**前置條件**：快速開始第 1～4 步，再產生 Rocchio 與 RM3 擴展檔：

```sh
uv run python src/main.py qe rocchio     # → output/expansions/rocchio__d10_t20.jsonl（不呼叫 API）
uv run python src/main.py qe rm3         # → output/expansions/rm3__d10_t20.jsonl（不呼叫 API）
```

**啟動**：

```sh
uv run python src/main.py demo           # 開 http://localhost:8501（--port 可改；Ctrl+C 結束）
```

可以從下拉選單選 WANDS 的 480 個 query（選取即查詢），也可以自由輸入。自由輸入的文字（去空白、轉小寫後）若等於某個 WANDS query，視為該 query。

**三欄**：
- **第一欄**：排序模型，欄內下拉切換 BM25／BM25F-b（預設 BM25）。
- **第二欄**：偽相關回饋（PRF），欄內下拉切換 Rocchio／RM3（預設 Rocchio）。兩者都把原 query 的前 10 名當成相關文件，從中挑 20 個擴展詞，差別在挑詞的公式：Rocchio 取回饋文件 tf·idf 向量的平均（重視在這幾份文件中常見、在全庫中少見的詞）；RM3 依各文件與 query 的相關程度（BM25 分數）加權，累加詞在文件中的出現比例（相關性模型 `P(w|R)`）。
- **LLM**：以 LLM 產生的擴展詞。
- 第二、三欄是 QE 後的 query，固定以 BM25 計分（不隨第一欄切換）。欄首顯示擴展詞的來源（擴展檔／demo 快取／即時）與 λ（取自 `[qe]`：Rocchio 0.6、RM3 0.5、LLM 0.5）。WANDS query 讀擴展檔；自由輸入時，Rocchio、RM3 即時計算，LLM 走 `[demo] llm` 的設定（見下文）。
- 送出時所有方法都會計算，欄內切換只換顯示的結果、不重新查詢；跨欄名次與 nDCG@10 依目前顯示的三欄。

**畫面標示**：
- 卡片標題前的圓點是 qrels 標註（只有 WANDS query 有）：🟢 Exact、🟠 Partial、🔴 Irrelevant、⚪ 未標註。WANDS query 的各欄另外顯示 nDCG@10。
- 詞的顏色：**藍色**是原 query 詞，**橘色**是擴展詞。欄首列出加權 query 的詞與權重，卡片中的商品文字也以同樣顏色高亮。
- 展開卡片可以看到商品原文、它在其他欄的名次，以及分數拆解。

**設定**：`config.toml` 的 `[demo]`，各鍵的說明見該檔註解。主要設定如下：
- `columns`：欄位清單；
- `top_k`：每欄顯示的卡片數；
- `port`：網址的埠號；
- `rocchio_expansion`、`rm3_expansion`、`llm_expansion`：擴展檔路徑；
- `llm`：自由輸入的 LLM，`live`（預設，需要 API key）或 `mock`（fixture 的固定回應，不需要 key）；
- `llm_reuse_cache`：自由輸入的 LLM 是否重複使用 demo 快取（預設 `true`，見下文）；
- `llm_timeout_s`：即時 LLM 單次連線的逾時（預設 5 秒）。SDK 失敗時會自動重試 2 次，因此設為 5 秒時，最壞等待約 17 秒（實測 16.7 秒：3 次 × 5 秒，加上重試之間的等待）。

本機覆寫寫在 `config.local.toml`（見[環境](#環境)）。

### 即時 LLM

預設 `llm = "live"`（[D-44](docs/specs/DECISIONS.md#決策紀錄)）：

- **WANDS query**：LLM 欄一律讀擴展檔，不呼叫 API。
- **自由輸入**：先正規化（去除頭尾空白、合併連續空白、轉小寫），所以 `Red Sofa` 與 ` red  sofa ` 視為同一個 query。**第一次送出時呼叫一次 API**，成功的結果寫入 demo 快取 `output/cache/llm_demo/`；之後再送出相同的 query（model、prompt、參數也相同），直接重複使用 demo 快取、不再呼叫 API。LLM 欄的來源顯示「demo 快取」或「即時 LLM」。換了 model、prompt 或參數就視為新的 query，會再呼叫一次；快取檔損壞時也會改為即時呼叫。

`openai` 已包含在預設安裝的 `web` 分組，`uv sync` 後即可使用。自由輸入要使用 LLM 擴展，需要設定 API key：讀取順序見 [DECISIONS](docs/specs/DECISIONS.md#決策紀錄) 的 D-17（2026-12-19），一般設環境變數 `LLM_API_KEY` 即可（例如 `export LLM_API_KEY=...` 後再啟動 demo）。key 不得寫進 `config.toml`。

**沒有 API key 時**（或缺少 `openai` 套件），demo 照常啟動：WANDS query 與其他欄不受影響，demo 快取裡已有的自由輸入照常顯示；未查過的自由輸入，LLM 欄顯示「未設定 API key，自由輸入無法使用 LLM 擴展」與設定方式。這是設定問題，重試無效，設定完成後重新啟動 demo。不想設定 key 時，在 `config.local.toml` 加上：

```toml
[demo]
llm = "mock"              # 自由輸入改用 fixture 的固定回應
# llm_reuse_cache = false # 每次都即時呼叫（不重複使用 demo 快取；D-43）
```

免費額度的數字見[成員 B 的 T05 計畫 §0](plans/.done.T05-qe.md#0-決策摘要與待定事項)。demo 快取不會進入任何評估（[CONTRACTS §9-7](docs/specs/CONTRACTS.md#9-技術注意事項)）。即時呼叫失敗或逾時，只有 LLM 欄顯示錯誤，可以再按一次「搜尋」重試；`llm_timeout_s` 為單次連線的逾時，SDK 失敗時會自動重試 2 次，因此設為 5 秒時，最壞等待約 17 秒（實測 16.7 秒：3 次 × 5 秒，加上重試之間的等待）。

### 新 clone 的 repo：取得擴展檔

`output/` 不進版控。擴展檔的交接方式（D-05）尚未定案，見 [CONTRACTS §1.1](docs/specs/CONTRACTS.md#11-交接產物的版控)。

- **Rocchio**、**RM3**：執行上方的 `qe rocchio`、`qe rm3`。不執行時，demo 照常啟動，WANDS query 的該欄改為即時計算，終端機會印出提示。
- **LLM**：向成員 B 取得正式快取，放到 `output/cache/llm/`，再執行：
  ```sh
  uv run python src/main.py qe llm-generate --postprocess-only   # 只讀快取，不呼叫 API
  ```
  會產生 `output/expansions/llm__gemini-3.5-flash-lite__v1.jsonl`。在取得之前，demo 照常啟動，WANDS query 的 LLM 欄顯示「缺少 LLM 擴展檔」與取得方式，其他欄不受影響。放好檔案後請重新啟動 demo。

## 環境

所有指令都在 `term-project/` 下執行。

```sh
uv sync                      # core + dev + web（含 demo 即時 LLM 用的 openai）
uv sync --group verify       # 選配：Pyserini 驗證（需要 JDK 21；見快速開始第 7 步）
uv run python src/main.py env            # 環境檢查（--verify 另檢查 Java、pyserini）
```

本機設定：複製 `config.local.toml.example` 為 `config.local.toml`（不進版控），逐鍵覆寫 `config.toml`。

## 資料

WANDS 需要手動下載至 `dataset/raw/`，步驟、來源 commit 與授權見 [docs/specs/DATA.md](docs/specs/DATA.md)。下載後執行：

```sh
uv run python src/main.py data inspect   # schema 探查；結果見 docs/reports/data_report.md
uv run python src/main.py data build     # → output/processed/wands/ 的 queries.tsv、corpus.jsonl、qrels.tsv（--only 只產出其中一個）
uv run python src/main.py data validate  # 驗證處理後資料；有 FAIL 時 exit code 1
uv run python src/main.py data stats     # 統計 CSV → output/data/data_stats.csv
```

features 篩選與 qrels 去重規則見 `config.toml` 的 `[data]`（D-09、D-23）。

## 子命令

```sh
uv run python src/main.py --help
```

## 測試

unittest；測試檔 `[filename].test.py` 與被測模組放在同一目錄，逐檔執行（CONTRACTS §1.2）：

```sh
for t in src/*.test.py src/qe_ir/*/*.test.py; do uv run python "$t" || break; done
```
