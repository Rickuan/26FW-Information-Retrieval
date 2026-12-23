# term-project Agent 規則

本檔只適用於 `term-project/`。分支、commit、PR、planning 檔、測試、依賴管理、輸出目錄等規則一律遵循 repo 根目錄 `AGENTS.md` 的 Part I；根目錄 Part II 為 HW1 專屬，不適用於本專案。

## 開工前

1. **先詢問使用者是成員 A 還是成員 B**，之後只執行該成員 TASKS 檔中的 task；共同 task 需先與另一位成員協調。
2. 依序閱讀：
   - 成員 A：[OVERVIEW](docs/OVERVIEW.md) → [CONTRACTS](docs/specs/CONTRACTS.md) → [TASKS_A](docs/specs/TASKS_A.md) → [DECISIONS](docs/specs/DECISIONS.md)；需要時讀 [TASKS_SHARED](docs/specs/TASKS_SHARED.md)、[DATA](docs/specs/DATA.md)
   - 成員 B：[OVERVIEW](docs/OVERVIEW.md) → [CONTRACTS](docs/specs/CONTRACTS.md) → [TASKS_B](docs/specs/TASKS_B.md) → [DECISIONS](docs/specs/DECISIONS.md)；需要時讀 [TASKS_SHARED](docs/specs/TASKS_SHARED.md)
   - **不需要也不應該讀另一位成員的 TASKS 檔**；跨成員的依賴與替代品見 CONTRACTS §8。
3. 確認即將開工的 task 所需決策（DECISIONS 中 ⏳ 項）。待定項目由誰決定，依「阻塞的 task」欄中該 task 所在的 TASKS 檔判斷（TASKS_A → 成員 A，TASKS_B → 成員 B，TASKS_SHARED → 共同；阻塞的 task 分屬多個 TASKS 檔時，算共同；DECISIONS 內文明寫由誰決定的，以內文為準，例如 D-22 為共同）；屬於所代表成員的，附預設建議詢問；屬於另一位成員的，不自行決定，記為待辦並通知；共同的，需先與另一位成員協調。

## 補充規則

- Planning 檔放在 `term-project/plans/`。
- planning file 以 epic 為單位，一個 epic 一份，放在 `plans/`，例如 `plans/T01-data.md`、`plans/T02-ranking.md`；同一 epic 內的各個 task 寫在同一份檔案的不同章節。
- T00（初期建置）不寫 planning file。
- 一個 epic 一個 PR（與 planning file 以 epic 為單位一致）；描述含DoD 勾選、是否變更契約；由另一位成員 review。
- 決策一律記入 [DECISIONS](docs/specs/DECISIONS.md) 的決策紀錄（日期、ID、決策、理由）。
- 契約變更依 [CONTRACTS](docs/specs/CONTRACTS.md) 開頭的規則處理。
- API key 只放環境變數或未追蹤檔案，不入版控。
- 同步環境時使用 `uv sync --locked --inexact`，不要移除本機已安裝的選配分組（verify、llm）；CI 不受影響。

## 全域 DoD（每個 task 皆需符合）

- [ ] 測試通過（至少 fixture 上的契約測試），測試規則見 CONTRACTS §1.2
- [ ] 參數與路徑皆來自 config，無 hardcode
- [ ] 產出符合 CONTRACTS；文字處理只呼叫 `analyze()`
- [ ] 新產生的 run 有 meta 檔；結果可進 `docs/reports/experiments.md`
- [ ] 程式碼有簡短 docstring；必要時更新 README
- [ ] 沒有未說明的新增依賴

## 行為規則

**可自行決定**：內部命名、模組內部實作、小型重構、測試寫法、圖表樣式。

**必須先確認**：契約或介面變更、評估協議變更、新增重量級依賴、刪減 scope、可能超出預算的 LLM 呼叫、任何對 baseline 的修改、任何屬於另一位成員的決策。

**一律禁止**：

- 在評估階段呼叫 LLM API；評估流程讀取 demo 快取（CONTRACTS §9）。
- 使用任何 WANDS query 或其 qrels 作為 few-shot 或調參依據（唯一例外：T04-06 的 5-fold CV 在訓練 fold 上選參數）。
- 在主表使用 CONTRACTS §6 以外的參數值。
- 為了讓結果好看而修改評估設定。
- 在 `analyze()` 以外自行斷詞。
- 將 API key 寫入程式碼或版控。
- 在沒有 fixture 測試的情況下合併新模組。

## 必須停止並詢問的情況

| 情況 | 處理 |
|---|---|
| 實際資料 schema 與 DATA.md 不符 | 停下，回報差異，更新 DATA.md 與 CONTRACTS 後再繼續 |
| BM25 baseline 分數明顯不合理 | 停下，先查資料處理與評估，不得繼續跑 QE 實驗 |
| Pyserini 比對未達 D-15 門檻 | 停下，先排除 `analyze()` 不一致與實作錯誤，回報結果 |
| Pyserini／Java 無法安裝 | 回報，由成員 A 決定替代方案 |
| LLM 呼叫預估成本超過 D-17 上限 | 停下，提出縮減方案 |
| 需要另一位成員的決策（依開工前第 3 步判斷）才能繼續 | 停下，通知該成員，先以 CONTRACTS §8 的替代品進行其他工作 |
| 需要變更 CONTRACTS | 先徵得兩位成員同意 |
