# term-project：WANDS 商品搜尋上的 Query Expansion

在 WANDS 上以自寫 BM25 為 baseline，比較 Rocchio、RM3、LLM-QE，並比較 TF-IDF VSM 與兩種 BM25F。專案全貌見 [docs/OVERVIEW.md](docs/OVERVIEW.md)，規格見 [docs/specs/CONTRACTS.md](docs/specs/CONTRACTS.md)，開發規則見 [AGENTS.md](AGENTS.md)。

> 狀態：資料處理（T01）與排序引擎 T02-01～T02-07 已完成；正式引擎支援四個 model（vsm、bm25、bm25f_a、bm25f_b）與 `explain`。各子命令的實作進度見 `uv run python src/main.py --help` 與 [docs/specs/TASKS_A.md](docs/specs/TASKS_A.md)、[docs/specs/TASKS_B.md](docs/specs/TASKS_B.md)。

## 快速開始

從零開始依序執行即可得到 BM25 baseline run。所有指令都在 `term-project/` 下執行；輸出全部在 `output/`（不進版控）。

### 1. 環境需求與安裝

- Python ≥ 3.12、[uv](https://docs.astral.sh/uv/)；記憶體建議 ≥ 8 GB（建索引峰值約 0.75 GB），磁碟 ≥ 5 GB。
- 選配的 Pyserini 驗證另需 JDK 21（第 7 步）。

```sh
uv sync                                  # core + dev（含 ranx）→ .venv/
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
for t in src/*.test.py src/qe_ir/*.test.py; do uv run python "$t" || break; done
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

## 環境

所有指令都在 `term-project/` 下執行。

```sh
uv sync                      # core + dev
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
for t in src/*.test.py src/qe_ir/*.test.py; do uv run python "$t" || break; done
```
