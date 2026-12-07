# B5：截圖、文件與作業打包

> 對應藍圖：[hybrid_rag_plan.md](hybrid_rag_plan.md) §3.5（截圖/README/打包）、§4；相依：B3（`cli`）、B4（`evaluate`）、C2（全量驗收與報告段落）。

## 1. 範圍與目標
- 產生作業規定之展示截圖（有 RAG vs 無 RAG 對照）。
- 撰寫 `HW3/README.md` 與一頁說明文件（彙整 A、B 兩線段落）。
- 於乾淨環境驗證可重現性，並依規定打包繳交壓縮檔。

## 2. 交付產物清單
- **展示截圖**（建議存於 `HW3/output/` 或報告附件，不進 git tree）：
  - 來源：`main.py query "<q>" --compare` 輸出。
  - 數量：至少 **3 題 fact 題** + **每位成員的 token 題各 1 題**（共 ≥ 5 張）。
  - 畫面必含：問題、無 RAG 回答、有 RAG 回答、引用的 Document ID（`clueweb09-en0000-04-*`）。
- **`HW3/README.md`**（格式比照 `HW1/README.md`、`HW2/README.md`）：
  - 環境與套件：`Python ≥ 3.12`、`uv sync`（於 `HW3/` 執行）、NLTK `stopwords` 手動下載指令、Ollama ≥ v0.11.10 與 `ollama pull`（`qwen3:8b`、`embeddinggemma`）。
  - 資料與建置：`04.warc` 放置位置、`tools/inject_warc.py` 產生 `04_injected.warc`、開發期 `search.py` 檢查（需 `HW2/index`）、`main.py build`（含 `--limit` / `--force` 與預估耗時）。
  - 查詢與評估：`query`（`--mode` / `--compare`）、`eval`、`config.local.toml` 用途、系統特色與困難解決方案。
- **一頁說明文件**（彙整 A 提供的數據/段落與 B 的部分）：
  - 主要特色（Hybrid RRF、引用來源、無 RAG 對照、檢索評估表、可續跑建置）、主要困難與解法、執行環境需求、組員分工表。
- **打包檔（`.zip`）**：
  - 單一壓縮檔僅含 `HW3/`（**不含** `HW1/`、`HW2/`、`04.warc`、`04_injected.warc`、`scratch/`、`config.local.toml`）。

## 3. 驗收標準（AC）
- [ ] 截圖涵蓋 ≥ 3 題 fact 題與所有成員的 token 題，且清楚顯示無 RAG vs 有 RAG 差異與引用 ID。
- [ ] 在乾淨的 repo clone 上，完全依照 `HW3/README.md` 步驟可從 `04.warc` 重建 `04_injected.warc`、執行 `build --limit 200`、`query --compare` 與 `eval`。
- [ ] 所有既有單元測試通過：`for f in src/rag/*.test.py; do uv run python "$f" || break; done`。
- [ ] 壓縮檔檔名與內容符合課程繳交規定（確認是否包含全量 `HW3/index/` 與 `HW3/store/`）。

## 4. 目前進度與接續指南（2026-12-06 交接）
- **已有成功全量測試產物**（本機 `~/Downloads/20261204-1401-final/`，對應 `main` `e5f9bfa`，無需重跑）：
  - 全量 `qwen3:8b` 正式結果：`retrieval_eval.md`（Hybrid Hit@5 0.900、fact 0.875、paraphrase 1.000、token 1.000；程式實算為 MRR@5）、`compare.md`（無 RAG 0/10 vs Hybrid 8/10）、`analysis.md`（含 `f04`/`f08` 限制分析）。
  - 截圖已備妥 6 張（`screenshots/`：`f01`、`f02`、`f06`、`f07`、`t01`、`t02`），報告素材已合併至 `HW3/docs/report-notes.md`。
- **接下來要做**：
  1. 先與使用者確認 **C1（`testset.jsonl`）是否以現有 10 題定案**（若補題需重跑全量 `eval`），定案後將 `hybrid_rag_plan.md` 的 `C1`/`C2` 標記為 `✅ done`。
  2. 確認第 5 節兩項打包規格後，依 `HW3/docs/report-notes.md` 與 `analysis.md` 撰寫 `HW3/README.md` 與一頁說明文件（補上 B 線分工與說明）。
  3. 於乾淨環境驗證重現並完成 `.zip` 打包（產物不進 git tree）。

## 5. 待確認事項（執行前先討論）
1. **繳交壓縮檔是否附上全量 `index/` 與 `store/`**：全量 `index/` + `store/`（含 `docstore.sqlite` 458 MB、`vectorstore/` 與 `embed_ckpt/` 379 MB）體積較大；需確認繳交平台大小限制，若附則可考慮排除 `embed_ckpt/`（僅建置續跑用），若不附則 README 須寫明重建指令與約 46 分鐘耗時。
2. **壓縮檔命名格式與一頁文件格式**：繳交前需向課程公告確認 `.zip` 檔名與一頁說明文件格式（PDF / Word / Markdown）。

## 6. Checklist
- [x] 取得全量 `query --compare` 截圖（6 張，存於 `~/Downloads/20261204-1401-final/screenshots/`）
- [ ] 撰寫 `HW3/README.md` 與彙整一頁說明文件
- [ ] 於乾淨環境依 README 跑通重現流程並完成打包檢查
