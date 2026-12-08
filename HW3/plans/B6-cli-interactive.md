# B6: `query --interactive` 互動模式規劃

- **分支**：`feat/b5-docs-package`（依使用者指示於此分支直接補齊）
- **目標**：補齊 `uv run python src/main.py query --interactive` 互動式問答模式，使 [HW3/README.md](../README.md) 範例與實際 CLI 行為一致。
- **影響檔案**：`HW3/src/rag/cli.py`、`HW3/src/rag/cli.test.py`

---

## 1. 介面與參數設計

- **`query` 位置參數**：改為 `nargs="?"`（預設 `None`）。
- **新增選項**：`--interactive`，啟用多輪互動式查詢（REPL）。
- **參數互斥與檢核（exit code `2`）**：
  - 未指定 `--interactive` 時，`query` 為必填且不可為純空白字串。
  - 指定 `--interactive` 時，不可同時傳入位置參數 `query`，避免單次執行與互動模式語意混淆。
  - 既有 `--compare` 與 `--mode` 互斥、`--k >= 1` 檢核維持不變。
  - `--mode`、`--k`、`--compare`、`--show-context`、`--no-cache` 皆可搭配 `--interactive` 使用。

---

## 2. 執行流程與架構

1. **抽取共用單題執行輔助函式**：
   - 將單次查詢的 `--compare` 與單一模式分派邏輯抽為 `_execute_query(question, ...)`，供單次模式與互動模式共用，避免邏輯重複。
2. **前置檢查（Fail-fast）**：
   - 進入互動迴圈前，若將使用檢索（`--compare` 或 `mode != "none"`），先執行 `get_config()` 與 `require_build_done(...)`；若尚未建置索引或設定異常，立即以 exit code `1` 結束，不進入提示迴圈。
3. **REPL 迴圈行為**：
   - 以 `input("Query> ")` 讀取使用者輸入（使用 `builtins.input` 便於單元測試 mock）。
   - **結束條件**：輸入 `exit`、`quit`、`:q`（不分大小寫），或觸發 `EOFError` / `KeyboardInterrupt` 時印出結束訊息並回傳 `0`。
   - **空白輸入**：略過並繼續等待下一題。
   - **單輪錯誤隔離**：互動模式中單題發生 `ValueError`（如 Ollama 暫時異常）或其他非致命例外時，印出友善錯誤至 `stderr` 後繼續迴圈，不中斷整個 session；若為 `ConfigError` / `BuildNotDoneError` / `EmbedMismatchError` 則回傳 `1` 結束。
   - **快取效益**：沿用 `use_cache = not bool(args.no_cache)`，同一個互動 session 內可重複使用已載入的 FAISS index、docstore 與 LLM 實例。

---

## 3. 決策理由

- 規格 [hybrid_rag_plan.md](hybrid_rag_plan.md) 將 `--interactive` 列為選做，但 `README.md` 已列出該指令；補實作僅需在現有 `cli.py` 外層包覆迴圈，改動小且可提升現場 demo 連續提問速度。
- 限制 `--interactive` 與位置參數 `query` 互斥，保持參數語意單純、不須處理「先跑一題再進 REPL」的混合狀態。

---

## 4. 驗收標準（AC）與子工項 Checklist

- [ ] `cli.py` 支援 `--interactive`，`query --interactive` 不再報 `arguments are required: query`
- [ ] 未帶 `--interactive` 且缺 `query` 或空白 `query` 回傳 exit code `2`；同時帶 `--interactive` 與 `query` 回傳 exit code `2`
- [ ] REPL 支援多輪查詢、空白略過、`exit`/`quit`/`:q`/`EOFError`/`KeyboardInterrupt` 正常結束（exit code `0`）
- [ ] `cli.test.py` 補齊上述情境單元測試並全數通過
- [ ] 實際於 `HW3/` 執行 `uv run python src/main.py query --interactive` 驗證可正常啟動、查詢與退出

### Commit 粒度規劃
1. `📝 doc(plan): add B6 cli interactive planning file`
2. `✨ feat(cli): add --interactive REPL mode and unit tests`
3. `📦 doc(plan): archive B6 planning file as done`（驗收通過後更名為 `.done.B6-cli-interactive.md`）
