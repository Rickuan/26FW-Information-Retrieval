# T07 分析與圖表（成員 B）

> 任務與 DoD 見 [TASKS_B](../docs/specs/TASKS_B.md)；產物路徑與契約見 [CONTRACTS §1、§1.3、§2、§8、§10](../docs/specs/CONTRACTS.md)；決策見 [DECISIONS](../docs/specs/DECISIONS.md)；評估參數見 [config.toml](../config.toml) `[eval]`。
> 程式置於 `src/qe_ir/analysis.py`、`src/qe_ir/plots.py`（測試為同目錄 `*.test.py`）；`analysis` 與 `figures` 子命令已註冊於 `src/main.py`；圖表輸出至 `output/eval/figures/`。

## Task Tracking（狀態：⏳ 待辦 ／ 🚧 進行中 ／ ✅ 完成）

| Task | 項目 | 狀態 | Commit 規劃 / hash |
|---|---|---|---|
| 規劃 | 確認依賴（`matplotlib`）、D-36 同 PR 處理、納入 `T07-05`～`T07-07` | ✅ | 已定案並鎖定 |
| D-36 | `evaluate.py` 交給 `ranx` 前與 `judged_at_k()` 統一依 `api.sort_key` 排序 | ⏳ | `fix(eval): align tie-breaking with api.sort_key (D-36)` |
| T07-01 | Per-query Δ 表（對 BM25 baseline）+ 贏／輸／平統計與圖（長條 + 散點） | ⏳ | `feat(analysis): add per-query delta and win/loss/tie stats` |
| T07-02 | Query 特徵抽取（`query_features.csv`）+ 分組分析（n、平均 Δ、CI、小樣本警語） | ⏳ | `feat(analysis): add query feature extraction and bucket analysis` |
| T07-03 | 案例研究產生器（top-k 贏／輸：query、擴展詞與權重、前 5 文件、標籤 → Markdown） | ⏳ | `feat(analysis): add win/loss case study markdown generator` |
| T07-05 | （加分 #2）擴展詞命中率：相關 vs 非相關 top 文件出現率（每 query 與整體） | ⏳ | `feat(analysis): add expansion term hit-rate analysis` |
| T07-06 | （加分 #3）Oracle 上限：每 query 取 baseline 與各 QE 方法較佳者 | ⏳ | `feat(analysis): add oracle upper-bound analysis` |
| T07-07 | （加分 #4）規則式選擇性擴展（可序列化 config 規則、selective runner、閾值掃描） | ⏳ | `feat(analysis): add rule-based selective expansion runner` |
| T07-04 | `figures` 子命令（`plots.py`）重現全部分析圖 + `analysis` CLI 整合 | ⏳ | `feat(plots): add figures CLI and analysis command` |
| 收尾 | 更新 `main.test.py`、跑真資料驗證、歸檔 `.done.T07-analysis.md`、更新 `TASKS_B.md` | ⏳ | 收尾獨立 commit |

## 0. 開工前待確認事項

| 項目 | 問題說明 | 預設建議 |
|---|---|---|
| **繪圖套件 `matplotlib`** | `pyproject.toml` 尚未安裝 `matplotlib`；依 `AGENTS.md §5.1` 記錄決策 | ✅ **已定**：`uv add --group dev matplotlib`（同步提交 `pyproject.toml` / `uv.lock`，CI 會安裝 `dev` 分組） |
| **D-36 同分排序修正** | `evaluate.py` 的 `_sorted_docs()` 與 `evaluate_run()` 交給 `ranx` 前未依 `api.sort_key` 排序 | ✅ **已定**：同 PR 第 0 步獨立 commit 修正並更新 `DECISIONS.md` D-36 |
| **加分項範圍** | `T07-05`（#2 命中率）、`T07-06`（#3 Oracle）、`T07-07`（#4 選擇性擴展） | ✅ **已定**：全部納入本分支完成 |
| **圖表輸出與 `output/` 規則** | 圖檔與 CSV 產於 `output/eval/`（不進版控，可由 `figures` / `analysis` 指令重現） | 沿用 `config.toml` `[eval].eval_dir`（預設 `output/eval`），不更動 `config.py` |
| **真索引評估與分析** | 本機已完成 `wands__bm25__rocchio__lam06`、`wands__bm25__rm3__lam05`、`wands__bm25__llm_v1__lam05` | 必做實作先以 fixture 驗證；完成後在真資料跑一次 `eval` → `analysis` → `figures` 並檢視產出 |

## 1. 整體架構與資料流

```
output/eval/per_query.csv ─┬─▶ analysis.py ──▶ win_loss_tie.csv / delta_by_query.csv
output/processed/queries ──┤               ──▶ output/eval/query_features.csv
output/expansions/*.jsonl ─┤               ──▶ bucket_analysis.csv
output/runs/*.trec + qrels ┘               ──▶ case_studies.md
                                │
                                ▼
                           plots.py (`figures` CLI) ──▶ output/eval/figures/*.png
```

### 模組職責（對齊 `CONTRACTS §1`）
- **`src/qe_ir/analysis.py`**：
  - 計算逐 query Δ（`method - baseline`）與贏／輸／平分類（`|Δ| < ε`，`ε` 讀自 `config.toml` `[eval].win_tie_epsilon`，預設 `0.01`，D-27）。
  - 抽取 query 特徵（`qid`、`query`、`token_len`（來自 `api.analyze()`）、`len_bucket`、`has_digit`、`baseline_ndcg10`、`difficulty_bucket`、`query_class`），輸出 `output/eval/query_features.csv`。
  - 分組統計（各組 `n`、平均 Δ、bootstrap 95% CI 複用 `evaluate.py`、`n < 20` 標示警語）。
  - 案例研究產生器（選 top-k 贏與 top-k 輸，輸出 query、擴展詞與權重、baseline/method 前 5 篇商品與 qrels 標籤）。
  - 提供 `analysis` 子命令介面（`HELP`、`add_arguments`、`run`）。
- **`src/qe_ir/plots.py`**：
  - 讀取 `analysis.py` 與 `per_query.csv` 產物，繪製並儲存 PNG 圖表至 `output/eval/figures/`：
    - `win_loss_tie_bar.png`（含 `n` 與 `ε` 註記）
    - `baseline_vs_method_scatter.png`（含 `y=x` 參考線、`n` 與 `ε` 註記）
    - `delta_by_bucket.png`（短 vs 長等分組平均 Δ 與 CI error bar）
  - 提供 `figures` 子命令介面（`HELP`、`add_arguments`、`run`）；使用 `Agg` backend 確保無 GUI 環境（CI）可執行。

## 2. 子工項規劃與驗收標準（AC）

### T07-01：Per-query Δ 表與贏／輸／平統計
- 讀取 `per_query.csv`（預設指標 `ndcg@10`）對齊 baseline 與各 QE 方法 `qid`。
- 以 `ε = eval_settings(cfg)["win_tie_epsilon"]` 分類：`Δ >= ε` → win、`Δ <= -ε` → loss、其餘 → tie。
- **AC**：fixture 上 win/loss/tie 計數與手算吻合；`ε` 變更可反映分類結果。

### T07-02：Query 特徵抽取與分組分析
- 呼叫 `api.analyze(query)` 計算詞數（短 1～2 詞、中 3～4 詞、長 5+ 詞）；偵測含數字（`\d`）；依 baseline `ndcg@10` 分桶（低/中/高難度）；保留 `query_class`（缺值標 `(missing)`）。
- 每組輸出 `n`、平均 Δ、信賴區間（複用 `evaluate.py` bootstrap），`n < min_group_size`（預設 20）標示 `small_sample_warning = true`。
- **AC**：產出 `output/eval/query_features.csv` 欄位完整；fixture 上分組與小樣本警語測試通過。

### T07-03：案例研究產生器
- 針對指定 QE 方法與 baseline，取 Δ 最大 k 筆（贏）與最小 k 筆（輸）。
- 結合 expansion jsonl（列出 top 擴展詞與權重）、run 檔前 5 筆 docid 與分數、qrels grade（缺者標 `unjudged`），輸出可直接貼入報告的 Markdown。
- **AC**：fixture 上輸出結構完整、含 query／擴展詞與權重／top-5 文件與標籤。

### T07-04：`figures` 子命令與 `analysis` CLI 整合
- 在 `plots.py` 實作 `figures` CLI，圖表皆含標題、軸標籤、`n` 與 `ε` 註記，使用 `Agg` backend。
- 同步在 `src/main.test.py` 更新 `analysis` 與 `figures` 為已實作子命令（避免 CI 失敗）。
- **AC**：`uv run python src/main.py analysis --help` 與 `figures --help` 正常；fixture 上可產生非空 PNG 與 CSV／Markdown 產物。
