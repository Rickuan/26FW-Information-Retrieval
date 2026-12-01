# B4：評估腳本（`rag/evaluate.py` → `main.py eval`）

> 對應藍圖：[hybrid_rag_plan.md](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/hybrid_rag_plan.md) §3.5；相依：B1（`llm`、`prompt`）、B2（`semantic` + `retrieve`）、C1（`eval/testset.jsonl`）。

## 1. 範圍與目標
- 實作 `main.py eval` 子指令，對 `eval/testset.jsonl` 執行批次評估並產出兩份報告：
  1. `output/compare.md`：無 RAG vs Hybrid RAG 生成對照（必做，截圖與報告依據）。
  2. `output/retrieval_eval.md`：詞彙 / 語意 / Hybrid 檢索指標表 + `semantic_min_score` 門檻檢查（必做）。

## 2. 對外介面與下游連接
- **向 `main.py` 註冊**（不修改 `main.py`）：`HELP`、`add_arguments(parser)`、`run(args) -> int`。
- **輸入**：`HW3/eval/testset.jsonl`（每行 `{"id", "type", "query", "gold_docids", "answer", "paraphrase"}`）。
- **輸出**（寫入 `paths(use_fixtures)["output_dir"]`，不進版控）：
  - `compare.md`：供人工檢視、C2 調參與 B5 截圖。
  - `retrieval_eval.md`：供 C2 檢查 `semantic_min_score` 與撰寫報告數據。

## 3. 實作要點
- **啟動檢查**：一啟動即呼叫 `require_build_done(paths(use_fixtures)["build_meta"])`，未完成直接 exit 1；自動建立 `output_dir`。
- **生成對照（`compare.md`）**：每題依序執行 `none`（`build_plain_chain`）與 `hybrid`（`retrieve(..., mode="hybrid")` + `build_rag_chain`），記錄題目、標準答案、無 RAG 回答、Hybrid RAG 回答與引用 `trec_id` 清單。
- **檢索評估（`retrieval_eval.md`）**：
  - 對每題跑 `lexical`、`semantic`、`hybrid`（取 `k = max(5, k_final)` 或固定至少 5 以算 Hit@5），計算 **Hit@1、Hit@5、MRR**（命中 `gold_docids` 任一篇即算）。
  - 分組統計：`all`、`fact`（再細分 `paraphrase: true` / `false`）、`token`。
  - **語意門檻檢查（必做）**：記錄「出現在 `semantic` 前 `k_each`、但不在 `lexical` 前 `k_each` 的 gold 文件及其語意分數」，若有任何分數 `< semantic_min_score`（0.30），於報告與 `stderr` 明確警告。
- **Fixtures 測試相容**：當 `use_fixtures = true`（假設 `--limit 200`），輸出至 `fixtures/output/`；計算指標時 `gold_docids` 是否過濾 `< N` 須於執行前確認。

## 4. 驗收標準（AC）
- [ ] `uv run python src/main.py eval` 在未建置時直接 exit 1，不寫出殘缺檔案。
- [ ] 在 `use_fixtures = true` 下完整跑通，正確產出 `fixtures/output/compare.md` 與 `fixtures/output/retrieval_eval.md`，不覆蓋正式 `output/`。
- [ ] `retrieval_eval.md` 包含分組 Hit@1 / Hit@5 / MRR 表格，以及「只出現在語意路之 gold 分數」檢查表。
- [ ] 全量跑完後（C2），token 題 hybrid 穩定命中埋入文件，且無 gold 被 `semantic_min_score` 誤刪（或已回報調降）。

## 5. 待確認事項（執行前先討論）
1. **Fixtures 模式下的 `gold_docids` 過濾**：`testset.jsonl` 中多數 fact 題的 `gold_docids` 可能 `>= 200`，在 `use_fixtures = true` 跑 `eval` 時，是要自動略過無有效 gold 的題目，還是提示使用者（或加 `--limit` 參數）？
2. **門檻檢查的取用方式**：`retrieve(mode="semantic")` 預設只回傳 `k_final`（5 篇），但門檻檢查需要看語意路前 `k_each`（20 篇），因此 `eval` 應呼叫 `retrieve(q, k=k_each, mode="semantic")` 來取得完整前 `k_each` 篇？
3. **CLI 參數擴充**：是否需要 `--skip-llm`（只重跑 `retrieval_eval.md`，方便 C2 快速調參不用重等 LLM 生成）？

## 6. Checklist
- [ ] 實作 `rag/evaluate.py`（`HELP`、`add_arguments`、`run`、指標計算）
- [ ] 實作 `compare.md` 與 `retrieval_eval.md`（含語意門檻檢查）輸出
- [ ] 以 `use_fixtures = true` 驗證產出格式與錯誤處理
