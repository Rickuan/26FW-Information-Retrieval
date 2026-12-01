# B1：LLM 與 Prompt Chain（`rag/llm.py`、`rag/prompt.py`）

> 對應藍圖：[hybrid_rag_plan.md](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/hybrid_rag_plan.md) §3.1–3.2；相依：A1（`rag/config.py`）。

## 1. 範圍與目標
- 建立 Ollama LLM 實例（關閉 Qwen3 思考模式，支援 `config.local.toml` 切換開發模型）。
- 建立有 RAG（附引用 ID）與無 RAG（baseline）兩條 LangChain LCEL chain，供下游 `cli.py`（B3）與 `evaluate.py`（B4）共用。

## 2. 對外介面與下游連接
- **`rag/llm.py`**
  - `get_llm(cfg: dict | None = None) -> BaseChatModel`：讀取 `[llm]` 設定建立 `ChatOllama(model, temperature, num_ctx, reasoning=not disable_thinking, validate_model_on_init=True)`。
  - 例外契約：Ollama 未啟動或模型未 pull 時，`validate_model_on_init=True` 會拋出 `ValueError`（由呼叫端 B3/B4 捕捉並寫入 `stderr`，exit 1）。
- **`rag/prompt.py`**（被 B3 `cli.py`、B4 `evaluate.py` 呼叫）
  - `format_docs(docs: list[Document], max_words: int | None = None) -> str`：將檢索到的 `Document` 格式化為 `[<trec_id>] (<url>)\n<passage>`，超長依 `prompt_passage_max_words` 截斷並加 `...`；空清單時不補空白段落。
  - `build_rag_chain(llm: BaseChatModel | None = None) -> Runnable`：輸入 `{"question": str, "docs": list[Document]}`，輸出 `str`（已剝除殘留 `<think>...</think>`）。
  - `build_plain_chain(llm: BaseChatModel | None = None) -> Runnable`：輸入 `{"question": str}`，輸出 `str`（無 RAG baseline，system prompt 僅保留首尾兩句）。

## 3. 實作要點
- **思考模式防呆**：不可省略 `reasoning=False`；輸出解析層統一以正則剝除殘留 `<think>...</think>` 並 `.strip()`。
- **動態文件數**：`semantic_min_score` 過濾後，`docs` 可能少於 `k_final` 筆（如學號查詢僅 3 篇），`format_docs` 只放實際文件。
- **Prompt 調校原則**：開發期可用 `qwen3:1.7b` 驗證串接，但最終 prompt 定稿與幻覺檢查必須在 `qwen3:8b` 上完成。

## 4. 驗收標準（AC）
- [ ] `get_llm()` 可依 `config.toml` / `config.local.toml` 正確切換模型，`reasoning=False` 生效，回答不含 `<think>`。
- [ ] Ollama 未啟動或模型不存在時，`get_llm()` 立即 raise `ValueError`。
- [ ] `build_rag_chain()` 在傳入 0 篇、少於 `k_final` 篇、及超過 `prompt_passage_max_words` 的文件時皆能正常輸出，且能正確引用 `[trec_id]`；無答案時回覆 `"I don't know based on the given documents."`。
- [ ] `build_plain_chain()` 不依賴文件即可回答，且不捏造引用 ID。

## 5. 待確認事項（執行前先討論）
1. **檢索為 0 篇時的行為**：當 `docs == []`（例如全停用詞或全部被 `semantic_min_score` 過濾），`build_rag_chain` 是仍送進 LLM（讓它依 system prompt 回 `"I don't know..."`），還是直接短路回傳固定字串？
2. **截斷單位**：`prompt_passage_max_words` 依 `text.split()` 空白切詞計算（與 `passages.py` 一致），是否需額外處理字元上限？
3. **`get_llm()` 快取與重用**：B4 `eval` 會連續跑多題，是否在 `llm.py` 或呼叫端重用同一個 `BaseChatModel` 實例？

## 6. Checklist
- [ ] 實作 `rag/llm.py`（`get_llm`）並於本機 Ollama 實測連線與錯誤處理
- [ ] 實作 `rag/prompt.py`（`format_docs`、輸出清理、`build_rag_chain`、`build_plain_chain`）
- [ ] 以小測試驗證兩條 chain 與 `qwen3:8b` 輸出格式
