# term-project：WANDS 商品搜尋上的 Query Expansion

在 WANDS 上以自寫 BM25 為 baseline，比較 Rocchio、RM3、LLM-QE，並比較 TF-IDF VSM 與兩種 BM25F。專案全貌見 [docs/OVERVIEW.md](docs/OVERVIEW.md)，規格見 [docs/CONTRACTS.md](docs/CONTRACTS.md)，開發規則見 [AGENTS.md](AGENTS.md)。

> 狀態：骨架（T00-01）。各子命令的實作進度見 `uv run python src/main.py --help` 與 [docs/TASKS_A.md](docs/TASKS_A.md)、[docs/TASKS_B.md](docs/TASKS_B.md)。

## 環境

所有指令都在 `term-project/` 下執行。

```sh
uv sync                      # core + dev
uv sync --group verify       # 選配：Pyserini 驗證（需要 Java）
uv run python src/main.py env            # 環境檢查（--verify 另檢查 Java、pyserini）
```

本機設定：複製 `config.local.toml.example` 為 `config.local.toml`（不進版控），逐鍵覆寫 `config.toml`。

## 資料

WANDS 需要手動下載至 `dataset/raw/`，步驟、來源 commit 與授權見 [docs/DATA.md](docs/DATA.md)。下載後執行：

```sh
uv run python src/main.py data inspect   # schema 探查；結果見 docs/data_report.md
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
