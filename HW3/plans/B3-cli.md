# B3：查詢 CLI（`rag/cli.py` → `main.py query`）

> 對應藍圖：[hybrid_rag_plan.md](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/hybrid_rag_plan.md) §1.2、§3.4；相依：B1（`llm`、`prompt`），可先以 `fake_retrieve()` 開發，待 B2 完成後切換 `retrieve()`。

## 1. 範圍與目標
- 實作 `main.py query` 子指令，提供單題檢索回答（`--mode`）與無 RAG vs Hybrid RAG 對照輸出（`--compare`）。
- 支援選做功能：`--interactive` 互動模式、`--show-context` 顯示送進 LLM 的 prompt。

## 2. 對外介面與下游連接
- **向 `main.py` 註冊**（不修改 `main.py`）：
  - `HELP: str`
  - `add_arguments(parser: argparse.ArgumentParser) -> None`
  - `run(args: argparse.Namespace) -> int`（回傳 exit code：0 成功、1 執行/前置錯誤、2 參數不合法）
- **呼叫上游模組**：
  - `rag.config`：`get_config()`、`paths(use_fixtures)`、`require_build_done()`
  - `rag.retrieve`：`retrieve(query, k=args.k, mode=...)`（B2 完成前先用檔內暫時 `fake_retrieve()`，B2 完成後切換）
  - `rag.llm` & `rag.prompt`：`get_llm()`、`build_rag_chain()`、`build_plain_chain()`、`format_docs()`

## 3. 實作要點
- **參數設計**：
  - 位置參數 `query`（非 `--interactive` 時必填；`--interactive` 時不可同時給或忽略需明確定義）。
  - `--mode {none, lexical, semantic, hybrid}`（預設 `hybrid`）、`--k <int>`（預設取 `config.retrieval.k_final`）、`--compare`、`--interactive`、`--show-context`。
- **建置完成檢查（Early Fail）**：
  - `--mode none` 不需建置產物，不呼叫 `require_build_done`。
  - `--compare` 必須在**開始生成前**先呼叫 `require_build_done(paths(use_fixtures)["build_meta"])`，未完成直接寫 `stderr` 並 exit 1，避免浪費時間產生無 RAG 回答。
- **輸出格式契約**：
  - `stdout`：`=== Answer (mode: <mode>) ===` 接回答；有 RAG 模式接 `=== References ===`，依實際筆數編號 `1. Document ID#: <trec_id> | <url> | sources: <a+b> | score: <f:.6f>` 與 `"...passage 前 30 字..."`。
  - `--compare`：依序輸出 `none` 與 `hybrid` 兩段結果，中間以明顯分隔線區隔（供 B5 截圖使用）。
  - `stderr`：檢索耗時、生成耗時、錯誤訊息（如 `BuildNotDoneError`、`EmbedMismatchError`、Ollama `ValueError`）。

## 4. 驗收標準（AC）
- [ ] `uv run python src/main.py query --help` 正常顯示說明；不修改 `main.py`。
- [ ] `--mode none` 在未建置或 Ollama 啟動時可獨立運作；`--compare` 在未建置時於產生無 RAG 回答前即 exit 1。
- [ ] `stdout` 輸出格式與 §3.4 完全相符（含檢索結果少於 `k` 筆時不補空白、不報錯），`stderr` 輸出耗時。
- [ ] 切換真實 `retrieve()` 後，`--compare` 可同時展示 fact 題與 token 題的無 RAG vs Hybrid RAG 差異。

## 5. 待確認事項（執行前先討論）
1. **參數互斥與檢查**：`--compare` 與 `--mode` 同時指定時，是要報錯（exit 2）還是以 `--compare` 為主並忽略 `--mode`？`--k <= 0` 時如何回報？
2. **passage 前 30 字定義**：References 顯示的「前 30 字」是指前 30 個英文單字（`split()[:30]`）還是前 30 個字元？
3. **`--interactive` 的實作優先序**：是否於 B3 一併實作，或先完成必做項目（`--mode`、`--compare`）再補選做功能？

## 6. Checklist
- [ ] 實作 `rag/cli.py`（`HELP`、`add_arguments`、`run`）與 `fake_retrieve()` 驗證
- [ ] 實作 `--compare` 雙段輸出與 `require_build_done` 前置檢查
- [ ] B2 完成後移除 `fake_retrieve()`，切換為 `rag.retrieve.retrieve` 並實測 `--compare`
