# B2：語意檢索與整合（`rag/semantic.py` + `rag/retrieve.py`）

> 對應藍圖：[hybrid_rag_plan.md](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/hybrid_rag_plan.md) §2.7、§3.3；相依：A3（`vectorstore.py`）、A4（`build.py`）、A5（`retrieve.py`）。

## 1. 範圍與目標
- 實作 `SemanticRetriever(BaseRetriever)`，對 FAISS 向量庫查詢、依 `docid` 去重並補齊 docstore metadata。
- 將 `SemanticRetriever` 接進 `rag/retrieve.py` 的 `_semantic()`，解除 `semantic` / `hybrid` 模式的 `NotImplementedError`。

## 2. 對外介面與下游連接
- **`rag/semantic.py`**（被 `rag/retrieve.py` 與 B4 `evaluate.py` 使用）
  - `SemanticRetriever(BaseRetriever)`：
    - 屬性：`k: int`（預設取自 `config["retrieval"]["k_each"]`）、`vectorstore`（`FAISS`）、`docstore`（`DocStore`）。
    - `@classmethod def from_config(cls, cfg: dict | None = None) -> SemanticRetriever`：與 `LexicalRetriever.from_config` 介面一致。
    - `_get_relevant_documents(query: str, *, run_manager=None) -> list[Document]`：回傳至多 `k` 篇，依分數遞減、同分依 `docid` 遞增；`metadata` 符合 §1.4 格式（`sources: ["semantic"]`、`score: float`、`rank: 1..n`）。
- **`rag/retrieve.py` 接線**（供 B3 `cli.py`、B4 `evaluate.py` 呼叫）
  - 僅修改 `_semantic()`，改為 `from rag.semantic import SemanticRetriever; return SemanticRetriever.from_config()`。

## 3. 實作要點
- **向量庫與 DocStore 載入**：透過 `load_vectorstore(cfg["runtime"]["use_fixtures"])` 與 `DocStore(paths(use_fixtures)["docstore"])` 開啟；**禁止**自行呼叫 `FAISS.load_local`、建立 `OllamaEmbeddings` 或匯入 `DistanceStrategy`。
- **查詢與去重**：呼叫 `vs.similarity_search_with_score(query, k=k_each * 3)`（分數為內積 cosine，越大越相似，須轉為 Python `float`）；同一 `docid` 保留最高分 passage，**同分依 `docid` 遞增排序**（避免相同內容頁面如授權條款造成順序不確定）。
- **資源生命週期**：`SemanticRetriever` 由 `_semantic()` `@cache` 單例持有，需確認 `DocStore` 唯讀連線於 process 期間安全重用（`check_same_thread=False` 已由 A2 開啟）。

## 4. 驗收標準（AC）
- [ ] `fixtures` 模式下，`retrieve(q, mode="semantic")` 與 `retrieve(q, mode="hybrid")` 正常回傳且無 `NotImplementedError`。
- [ ] 未執行 `build` 時呼叫 `SemanticRetriever.from_config()`，由 `load_vectorstore` 正確拋出 `BuildNotDoneError`。
- [ ] 回傳的每個 `Document` 皆含完整 §1.4 metadata（`docid`、`trec_id`、`url`、`pid`、`score` 為 Python `float`、`rank`、`sources`），且 `docid` 不重複。
- [ ] 連續執行兩次相同查詢，同分文件的排序結果完全一致。
- [ ] 整合後執行既有單元測試（`passages.test.py`、`embed.test.py`、`fusion.test.py`）全數通過。

## 5. 待確認事項（執行前先討論）
1. **`k_each * 3` 候選不足時**：若某查詢因大量 passage 集中在少數幾篇長文件，導致去重後不足 `k_each` 篇，是否維持 `k_each * 3` 或需放大倍率（例如 `k_each * 5`）？
2. **DocStore 找不到 `docid` 時**：規格寫 `get_doc` 找不到 raise `KeyError`；正常建置下不應發生，確認直接讓它拋出即可不吞錯？
3. **跨模組測試**：`semantic.py` 是否依 §1.5 規範不寫 unit test，改用 `fixtures`（`--limit 200`）做手動整合驗證？

## 6. Checklist
- [ ] 實作 `rag/semantic.py`（`SemanticRetriever`、`from_config`、去重與同分排序）
- [ ] 修改 `rag/retrieve.py` 的 `_semantic()` 接上 `SemanticRetriever`
- [ ] 以 `use_fixtures = true` 驗證 `lexical` / `semantic` / `hybrid` 三種模式與既有單元測試
