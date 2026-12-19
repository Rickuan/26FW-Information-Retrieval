# T06 評估與結果彙整（成員 B）

> 任務與 DoD 見 [TASKS_B](../docs/specs/TASKS_B.md)；輸出契約與評估協議見 [CONTRACTS §2、§7、§10](../docs/specs/CONTRACTS.md#10-評估協議)；決策見 [DECISIONS](../docs/specs/DECISIONS.md)。
> 程式置於 `src/qe_ir/evaluate.py`，測試置於 `src/qe_ir/evaluate.test.py`；`eval` 子命令註冊於 `src/main.py`。

## 0. 待討論與拍板事項（開工前確認）

以下為 `T06` 相關的待定決策（`⏳`）與實作邊界，請確認後再鎖定寫入 [DECISIONS](../docs/specs/DECISIONS.md)：

| 項目 | 預設建議（附理由） | 備選方案 |
|---|---|---|
| **D-23** 等級與二元門檻 | ✅ **已定**：主表維持 `{2, 1, 0}`、`binary_threshold=1`、`qrels_dedup="max"`；另做 `{3, 1, 0}`（$2^{\text{rel}}-1$）對照（不改主表） | 報告說明高相關數對 Recall@100 的影響 |
| **D-24** MAP 截斷深度 | ✅ **已定**：`map_depth = 1000`（與 run 深度一致，對應 TREC / `ranx` `map@1000`） | — |
| **D-26** 顯著性檢定與校正 | ✅ **已定**：`sig_test = "ttest"`（支援 `"fisher"`）、`alpha = 0.05`、`mtc_method = "holm"`（支援 `"none"`） | — |
| **D-27** 贏/輸/平門檻 ε | ✅ **已定**：`win_tie_epsilon = 0.01`（`\|Δ nDCG@10\| < ε` 視為平），供 `T07-01` 共用 | — |
| **加分項範圍** | ✅ **已定**：將 `T06-05`（#1 condensed-list）與 `T06-06`（#23 bootstrap CI）一併納入本 epic | — |
| **`config.py` `SCHEMA`** | ✅ **已定**：不更動 `config.py` `SCHEMA`；`config.toml` `[eval]` 補齊預設值，`evaluate.py` 採 `.get()` 安全回退 | — |

## 1. 整體架構與資料流

```
run (.trec) + qrels.tsv + config [eval]
  │
  ├─▶ evaluate_run()      ──▶ per_query.csv (run_name, qid, metric, value)
  ├─▶ significance_test() ──▶ sig_table (raw_p, adj_p, is_sig)
  └─▶ aggregate_metrics() ──▶ metrics.csv (run_name, metric, value) + Markdown 表
```

- **單一模組職責**：`src/qe_ir/evaluate.py` 提供 Python API 與 `eval` CLI（`HELP`、`add_arguments`、`run`），供 `T07`、`T04-01`、`T04-02` 及 `reproduce.py` 呼叫。
- **既有模組複用**：
  - `runs.read_run(path, depth=...)` 讀取與驗證 `.trec` run 檔，不重複寫 parser。
  - `testing.load_qrels()` 與 `testing.fixture_path()` 提供測試用 fixture；正式執行依 `config.toml` `[data] processed_dir` 與 `[paths] runs_dir`。
  - 指標參考值統一使用 `ranx`（已在 `pyproject.toml` `dev` 分組）。
- **`config.toml` `[eval]` 建議鍵**（不更動 `config.py` `SCHEMA`，由 `evaluate.py` `.get()` 回退）：

| 鍵 | 預設值 | 用途 |
|---|---|---|
| `grade_map` | `{ Exact = 2, Partial = 1, Irrelevant = 0 }` | 分級分數映射（D-23） |
| `binary_threshold` | `1` | 二元相關判定門檻（D-23） |
| `map_depth` | `1000` | MAP 截斷深度（D-24） |
| `alpha` | `0.05` | 顯著性檢定水準（D-26） |
| `sig_test` | `"ttest"` | 檢定方法：`ttest` / `fisher`（D-26） |
| `mtc_method` | `"holm"` | 多重比較校正：`holm` / `none`（D-26） |
| `win_tie_epsilon` | `0.01` | 贏/輸/平門檻 ε（D-27） |
| `eval_dir` | `"output/eval"` | `metrics.csv`、`per_query.csv` 輸出目錄 |

## 2. 子工項規劃與驗收標準（AC）

### T06-01：等級映射與二元門檻決策
- 確認 `[eval]` 設定（主表 `{2, 1, 0}`、`binary_threshold = 1`，並支援 `--grade-map` 或設定覆寫以產出 `{3, 1, 0}` 對照表）並補齊擴充鍵；更新 `DECISIONS.md`（D-23、D-24、D-26、D-27 狀態與決策紀錄，含 `{3, 1, 0}` 來自 $2^{\text{rel}}-1$ 之指數增益理由）。
- **AC**：`uv run python src/qe_ir/data.test.py` 與 `config.test.py` 全數通過。

### T06-02：評估包裝 + `judged@k`
- **指標定義**：
  - `ndcg@10`、`recall@100`、`map@{map_depth}`：透過 `ranx` 計算；將 fixture 產出的參考答案存為 `fixtures/eval/reference_metrics.json`，測試誤差 `<= 1e-6`。
  - `judged@10`：實作計算 top-10 檢索結果中出現在 qrels（含 grade=0）的比例，以極小手算案例驗證（CONTRACTS §7）。
- **邊界處理**：
  - query 在 qrels 中無任何正相關文件（如 WANDS query 366）或 run 中某 query 缺席（0 筆結果）：照實計算為 `0.0`，不報錯、不丟棄 query。
  - 未標註文件（不在 qrels 中）：視為 grade `0`（不相關，CONTRACTS §10）。
- **AC**：產出 `per_query.csv`（欄位 `run_name,qid,metric,value`），fixture 測試全數通過。

### T06-03：顯著性檢定包裝
- 輸入為 baseline run 與多個目標 run 的 per-query 分數（對齊相同 `qid` 順序）。
- 實作 `paired t-test`、`Fisher randomization test`（固定 seed，預設 10,000 次置換）與 `Holm-Bonferroni` 多重比較校正（支援 `none` 關閉）。
- **AC**：在 fixture 與合成假 run（明顯優於 baseline vs. 完全相同）上產生可預期之 p-value 與校正結果。

### T06-04：結果彙整與 `eval` CLI
- 讀取指定 run 清單或 `[paths] runs_dir/*.trec`，彙整輸出 `output/eval/metrics.csv`（`run_name,metric,value`）與 Markdown 比較表（含與 baseline 的 Δ 與顯著標記）。
- `eval` 子命令支援 `--runs` / `--baseline` / `--out-dir` 等選項，於 `src/main.py` 註冊；確認新增 run 檔後重跑即自動納入表內。

### T06-05 / T06-06：加分項（視第 0 節確認）
- **T06-05 Condensed-list**：過濾 run 中不在 qrels 的文件後重算 `ndcg@10`、`recall@100`、`map`（`judged@10` 必為 1.0，不重算），於 fixture 驗證與一般評估的差異。
- **T06-06 Bootstrap CI**：以 `[output] seed` 固定隨機種子，對 query 有放回抽樣（預設 1000 次）計算 95% 信賴區間，驗證可重現性。

## 3. 實作與 Commit Checklist

- [x] **Step 0**：與使用者確認第 0 節待討論事項，鎖定決策
- [x] **Commit 1**：更新 `DECISIONS.md`、`config.toml` `[eval]` 與提交 `plans/T06-eval.md`（T06-01）
- [x] **Commit 2**：`evaluate.py` 核心評估、`judged@k`、fixture 參考值與 `evaluate.test.py`（T06-02）
- [x] **Commit 3**：`evaluate.py` 顯著性檢定與多重校正 + 單元測試（T06-03）
- [ ] **Commit 4**：`metrics.csv` / Markdown 彙整 + `eval` CLI 與 `main.py` 註冊（T06-04）
- [ ] **Commit 5（若納入）**：`T06-05` condensed-list 與 `T06-06` bootstrap CI + 單元測試
- [ ] **收尾**：`plans/T06-eval.md` 更名為 `plans/.done.T06-eval.md`
