# IR HW3 — LLM + RAG（Hybrid Retrieval）實作規格與分工

> 本文件為 **HW3 頂層藍圖**（組員分工與 AI agent 實作依據）。介面、資料格式、檔名為雙方約定；修改前先更新本文件。
> 已完成工項的實作細節、實驗數據與 `VERIFY-01`–`15` 查證依據分別歸檔於 `plans/.done.A*.md` 與 `plans/.done.VERIFY-log.md`。

---

## 0. 系統概要

```
query
 ├─▶ 詞彙：stop+stem → HW2 VSM (ltc.ltc) → top-N 篇 → 每篇挑最佳 passage
 └─▶ 語意：embedding → FAISS (cosine)   → top-N passage → 依 docid 去重
       ▼
  RRF 合併（k=60，以 docid 為單位）→ top-k 篇 → Prompt（附引用 ID）→ ChatOllama → 回答 + References
```

- **評分重點**：(1) ClueWeb09 問題正確回答；(2) **埋入語料的特殊 token** 問題正確回答；(3) 展示**有 RAG vs 無 RAG** 差異。
- **語料**：沿用 HW1/HW2 的 `04.warc`（34,786 篇，`clueweb09-en0000-04-*`）。

---

## 1. 共同約定與工項追蹤

### 1.1 技術選型

| 項目 | 選擇 | 關鍵約束 |
|---|---|---|
| 環境 / 套件 | Python ≥ 3.12 + `uv`（於 `HW3/` 執行） | 獨立專案 `HW3/pyproject.toml`；鎖定 `charset-normalizer==3.5.2`（3.5.3 會改變 29 篇編碼解碼） |
| LLM / 框架 | LangChain（`core`、`ollama`、`community`）+ Ollama ≥ v0.11.10 | `qwen3:8b`（最終預設）；開發可用 `qwen3:1.7b` / `qwen3:4b-q4_K_M`（**禁用 `qwen3:4b`**，無法關思考） |
| Embedding / 向量庫 | `embeddinggemma`（dim=768）+ LangChain `FAISS`（`faiss-cpu`） | L2 normalize + 內積；RRF 自行實作（不用 `EnsembleRetriever`） |
| 詞彙 / 清理 | `HW3/src/hwlib/`（複製自 `HW2/src`，僅改相對 import） | 不使用 `warcio`；前處理（stop+stem）須與索引一致；NLTK 需 `stopwords` |
| Doc store / 測試 | SQLite（`sqlite3`）/ 標準函式庫 `unittest` | `spacy.blank("en")` 不需下載模型 |

### 1.2 目錄結構（`HW3/`）

標記【產】的目錄由程式執行時建立、不進版控（與 `config.local.toml`、`dataset/`、`scratch/` 一併列入 `.gitignore`）。

```
HW3/
├── pyproject.toml / uv.lock / config.toml / config.local.toml(本機)
├── src/
│   ├── main.py              # 子指令分派：build / query / eval（不需修改，各自實作 HELP/add_arguments/run）
│   ├── hwlib/               # HW2 模組副本 + README.md（只能透過 rag/hw_bridge.py 呼叫）(A)
│   └── rag/                 # 測試檔放同目錄：<模組>.test.py
│       ├── config.py / hw_bridge.py / build.py / embed.py / vectorstore.py  (A)
│       ├── docstore.py / passages.py / lexical.py / fusion.py / retrieve.py (A)
│       └── semantic.py / llm.py / prompt.py / cli.py / evaluate.py          (B)
├── tools/inject_warc.py     # 依 [[inject.tokens]] 從 04.warc 產生 04_injected.warc (A)
├── eval/testset.jsonl       # 測試題（進版控）
└── dataset/ | index/(【產】) | store/(【產】) | fixtures/(【產】) | output/(【產】)
```

### 1.3 設定與路徑契約（`config.toml` & `rag/config.py`）

- **`config.toml`**（路徑相對於 `HW3/`）：
  - `[corpus]`：`source_warc = "dataset/04.warc"`、`injected_warc = "dataset/04_injected.warc"`
  - `[llm]`：`model = "qwen3:8b"`、`temperature = 0`、`num_ctx = 8192`、`disable_thinking = true`
  - `[embed]`：`model = "embeddinggemma"`、`query_prefix = "task: search result | query: "`、`doc_prefix = "title: none | text: "`、`dim = 768`、`batch_size = 64`（前綴空白原樣保留）
  - `[retrieval]`：`k_each = 20`、`k_final = 5`、`rrf_k = 60`、`semantic_min_score = 0.30`、`passage_words = 300`、`passage_stride = 250`、`prompt_passage_max_words = 300`
  - `[paths]`：`index_dir = "index"`、`docstore = "store/docstore.sqlite"`、`vectorstore_dir = "store/vectorstore"`、`embed_ckpt_dir = "store/embed_ckpt"`、`build_meta = "store/build_meta.json"`、`fixtures_dir = "fixtures"`、`output_dir = "output"`
  - `[[inject.tokens]]`：每位成員一組 `{student_id, sentence, target_trec_ids}`（固定 3 篇 `text/html`，至少 1 篇 `docid < 200`，學號純數字且在原語料查無結果；本規格與程式不得寫死具體 ID）
- **`config.local.toml`**：逐鍵覆寫（表格遞迴合併），禁止修改 `[embed]`、`[paths]`、`[[inject.tokens]]`（違反 raise `ConfigError`）。設定 `[runtime] use_fixtures = true` 為切換 fixtures 的唯一方式（`query`/`eval` 改讀 `fixtures/<相對路徑>`；`build` 不讀此開關，改以 `--limit N` 決定）。
- **`rag.config` 介面**：`get_config() -> dict`、`paths(fixtures: bool) -> dict[str, Path]`、`require_build_done(build_meta_path) -> dict`（檢查存在且 `status == "done"`，否則 raise `BuildNotDoneError`）、`ConfigError(ValueError)`、`BuildNotDoneError(RuntimeError)`。

### 1.4 資料格式（Data Contract）

- **`docid`**：全系統統一 = HW2 `doc#` = TREC-ID 尾碼整數（`0..34785`）。
- **`store/docstore.sqlite`**：
  - `docs(docid INTEGER PRIMARY KEY, trec_id TEXT NOT NULL, url TEXT, text TEXT NOT NULL)`
  - `passages(pid INTEGER PRIMARY KEY, docid INTEGER NOT NULL REFERENCES docs(docid), start_word INTEGER NOT NULL, end_word INTEGER NOT NULL, text TEXT NOT NULL)`（`pid` 0..N-1 連續，有 `idx_passages_docid`）
- **`store/vectorstore/`**：`FAISS.save_local()` 輸出；Document metadata `{"pid": int, "docid": int}`、`id = str(pid)`。
- **`store/build_meta.json`**：恰好 9 欄 `{status, embed_model, query_prefix, doc_prefix, dim, passage_words, passage_stride, limit, inject_tokens}`（`status` 為 `"in_progress"` 或 `"done"`）。
- **檢索結果（LangChain `Document`）**：`page_content` = passage 文字；`metadata` = `{"docid": int, "trec_id": str, "url": str, "pid": int, "score": float, "rank": int, "sources": list[str]}`（`rank` 從 1 起算，`sources` 為 `["lexical", "semantic"]` 子集）。
- **統一介面（`rag/retrieve.py`）**：`retrieve(query: str, k: int | None = None, mode: Literal["lexical", "semantic", "hybrid"] = "hybrid") -> list[Document]`。
- **`eval/testset.jsonl`**（每行一題）：`{"id": "f01", "type": "fact"|"token", "query": "...", "gold_docids": [int], "answer": "...", "paraphrase": bool}`。

### 1.5 共同實作規範

1. 不得單方面修改 1.3、1.4 契約；新增待查事項沿用 `VERIFY-xx` 格式回報，不得猜測。
2. `hwlib` 僅能透過 `rag/hw_bridge.py` 呼叫；embedding 僅能使用 `rag/embed.py`（禁止他處建 `OllamaEmbeddings` 或加前綴）。
3. 參數一律讀自 config；進度與提示寫 `stderr`，結果寫 `stdout`。
4. **單元測試（`unittest`）**：僅涵蓋 `passages`、`fusion`、`embed`（自建小資料，不依賴 `fixtures/`）。檔頭需將 `HW3/src` 插入 `sys.path` 並用 `from rag.xxx import ...`。執行指令（於 `HW3/`）：`for f in src/rag/*.test.py; do uv run python "$f" || break; done`（不可用 `-m unittest`）。
5. 相依元件未完成前以同介面假實作（如 `fake_retrieve()`）先行開發；prompt 最終調整須在 `qwen3:8b` 上完成。

### 1.6 工項追蹤表（Task Tracking）

| 工項 | 負責 | 範圍 | 相依 | 狀態 | Planning 檔 |
|---|---|---|---|---|---|
| A1 | A | `hwlib`、`config`、`hw_bridge`、`inject_warc` | — | ✅ done | [`.done.A1-hwlib-config-bridge.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.A1-hwlib-config-bridge.md) |
| A2 | A | `docstore`、`passages` | A1 | ✅ done | [`.done.A2-docstore-passages.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.A2-docstore-passages.md) |
| A3 | A | `embed`、`vectorstore` | A2 | ✅ done | [`.done.A3-embed-vectorstore.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.A3-embed-vectorstore.md) |
| A4 | A | `main.py`、`build.py`、fixtures | A1–A3 | ✅ done | [`.done.A4-build.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.A4-build.md) |
| A5 | A | `lexical`、`fusion`、`retrieve`（含 RRF 規則定案） | A1–A4 | ✅ done | [`.done.A5-lexical-fusion-retrieve.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.A5-lexical-fusion-retrieve.md) |
| B1 | B | `llm.py`、`prompt.py`（LLM、RAG/Plain chain） | A1 | ✅ done | [`.done.B1-llm-prompt.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.B1-llm-prompt.md) |
| B2 | B | `semantic.py` + 接通 `retrieve.py` | A3, A4, A5 | ✅ done | [`.done.B2-semantic-retrieve.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.B2-semantic-retrieve.md) |
| B3 | B | `cli.py`（`main.py query`，`--compare`/`--show-context`/`--no-cache`） | B1, B2 | ✅ done | [`.done.B3-cli.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.B3-cli.md) |
| B4 | B | `evaluate.py`（`main.py eval`、`compare.md`、`retrieval_eval.md`） | B1, B2 | ✅ done | [`.done.B4-evaluate.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.B4-evaluate.md) |
| B5 | B | 截圖、`README.md`、一頁說明彙整與打包 | B3, B4, C2 | ⏳ todo | [`B5-docs-package.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/B5-docs-package.md) |
| C1 | **共同** | `eval/testset.jsonl`（每人 5–8 題 fact 題含 ≥ 2 題 paraphrase） | A1 | ⏳ todo | — |
| C2 | **共同** | 全量 `eval` 調參（`semantic_min_score`、`k_each`/`k_final`）、各自報告段落、乾淨 clone 重現 | B4, C1 | ⏳ todo | — |

---

## 2. 建置期與檢索端介面（A 線已完成）

- **`tools/inject_warc.py`**：於 `HW3/` 執行 `uv run python tools/inject_warc.py` 產生 `dataset/04_injected.warc`（見 `.done.A1`）。
- **`main.py build`（`rag/build.py`）**：依序執行 `index` → `norms` → `docstore` → `embed`（支援 checkpoint 續跑）→ `vectorstore`。支援 `--limit N`（產出至 `fixtures/`）與 `--force`（重清本次目標）。全量耗時約 46 分鐘（123,251 段）；`--limit 200` 約 40 秒（見 `.done.A4`）。
- **`rag/docstore.py`（唯讀介面）**：`DocStore(db_path)` 支援 `with`/`close()`，提供 `.get_doc(docid) -> Doc`、`.get_passage(pid) -> Passage`、`.get_passages_by_doc(docid) -> list[Passage]`、`.count_passages()`、`.iter_passages(start_pid=0)`（找不到 raise `KeyError`）。
- **`rag/vectorstore.py`**：`load_vectorstore(fixtures: bool) -> FAISS` 內部會呼叫 `require_build_done`、檢查 `embed` 設定一致性（不符 raise `EmbedMismatchError`）、以查詢模式 `PrefixedOllamaEmbeddings`（`num_gpu=0` CPU 執行，避免與 LLM 搶 GPU）及 `DistanceStrategy.MAX_INNER_PRODUCT` 載入並驗證 `IndexFlatIP` 與維度。
- **`rag/lexical.py`、`fusion.py`、`retrieve.py`**：
  - `LexicalRetriever` 走 `hw_bridge.preprocess` + `Ranker.search`（不經 HW2 query parser）；RRF 合併採 `1/(rrf_k + rank)`，**過濾「只出現在語意路且 cosine < `semantic_min_score`（0.30）」的文件**，同分時「兩路皆有 > 僅詞彙 > 僅語意 > docid 遞增」。
  - `retrieve()` 目前於 `semantic` / `hybrid` 模式會 raise `NotImplementedError`；B2 完成後於 `retrieve.py` 接上 `SemanticRetriever`（建議介面與 `LexicalRetriever` 一致：`from_config(cfg=None)` 與 `k` 屬性）。

---

## 3. 查詢期規格（B 線實作）

### 3.1 LLM（`rag/llm.py`）
- `get_llm() -> BaseChatModel`：建立 `ChatOllama(model=..., temperature=..., num_ctx=..., reasoning=not disable_thinking, validate_model_on_init=True)`。
- **必須傳入 `reasoning=False`**（否則 Qwen3 預設會思考並輸出 `<think>`）；chain 解析層仍須剝除殘留的 `<think>...</think>`。
- `validate_model_on_init=True` 連線失敗或模型不存在時會丟 `ValueError`，呼叫端（CLI / eval）須捕捉並寫到 `stderr` 後以 exit 1 結束。

### 3.2 Prompt 與 Chain（`rag/prompt.py`）
- `build_rag_chain()`（輸入 `{"question": str, "docs": list[Document]}`）與 `build_plain_chain()`（輸入 `{"question": str}`），以 `ChatPromptTemplate` 串接 `prompt | llm | 輸出解析`。
- RAG System Prompt：
  ```text
  You are a question-answering assistant. Answer ONLY using the documents provided.
  If the documents do not contain the answer, reply "I don't know based on the given documents."
  Cite the supporting documents using their bracketed IDs, e.g. [clueweb09-en0000-04-00001].
  Keep the answer concise.
  ```
- RAG User Prompt：`Documents:` 後依序放 `[<trec_id>] (<url>)\n<passage>`（每段最多 `prompt_passage_max_words` 字，超過截斷加 `...`），最後接 `Question: <question>`。無 RAG 版 system prompt 僅保留首尾兩句、user prompt 僅放問題。
- 檢索結果少於 `k_final` 筆時（如 `semantic_min_score` 過濾後），僅放入實際取得的文件，不補空白段落。

### 3.3 語意檢索（`rag/semantic.py`）
- `SemanticRetriever(BaseRetriever)`：啟動時呼叫 `load_vectorstore(cfg["runtime"]["use_fixtures"])` 與唯讀開啟 `DocStore(paths(...)["docstore"])`（不重複做 build 檢查或自行載入 FAISS/Embeddings）。
- 查詢：`vs.similarity_search_with_score(query, k=k_each * 3)`（分數為內積 cosine，越大越相似，須轉為 Python `float`）。
- 依 `docid` 去重保留最高分 passage，**同分依 `docid` 遞增排序**，取前 `k_each` 篇，並以 `get_doc(docid)` 補齊 `trec_id`、`url` 與 1.4 規定之 metadata。

### 3.4 CLI（`main.py query` → `rag/cli.py`）
- 實作 `HELP`、`add_arguments(parser)`、`run(args) -> int`。
- **必做**：`--mode {none, lexical, semantic, hybrid}`、`--k`、`--compare`（依序輸出無 RAG 與 Hybrid RAG 並以分隔線區隔）。**選做**：`--interactive`、`--show-context`。
- **建置檢查**：`--mode none` 不檢查；其餘模式由 retriever 啟動時檢查；`--compare` 須在**執行前**先呼叫 `require_build_done`，未完成直接 exit 1。
- **stdout 格式**：`=== Answer (mode: ...) ===` 與 `=== References ===`（依實際筆數編號：`1. Document ID#: <trec_id> | <url> | sources: ... | score: ...` + passage 前 30 字）；檢索與生成耗時寫到 `stderr`。

### 3.5 評估、截圖與交付（`rag/evaluate.py`、README、打包）
- **`main.py eval`**：啟動先呼叫 `require_build_done`，路徑（含 `output_dir`）取自 `paths(use_fixtures)`。
  - **生成對照（必做）**：每題跑 `none` 與 `hybrid`，寫入 `output/compare.md`。
  - **檢索評估與門檻檢查（必做）**：計算 lexical / semantic / hybrid 的 Hit@1、Hit@5、MRR（分 fact、fact-paraphrase、token），輸出 `output/retrieval_eval.md`；另須列出「**只出現在語意路前 `k_each` 的 gold 及其分數**」，若低於 `semantic_min_score` 須回報調降。
- **截圖**：從 `--compare` 挑選 ≥ 3 題 fact + 每人 1 題 token，須含問題、無 RAG / 有 RAG 回答、引用 ID。
- **README 與一頁說明**：比照 HW1/HW2 格式（含 `uv sync`、NLTK `stopwords`、`ollama pull`、Ollama 版本、`04.warc`、`inject_warc.py`、`build`/`query`/`eval` 用法、`config.local.toml`、主要特色與困難、分工）。
- **打包**：單一壓縮檔僅含 `HW3/`（不含 HW1/HW2 與 `04_injected.warc`），於乾淨 clone 照 README 驗證重現。

---

## 4. 共同工作與關鍵提醒

- **共同工作**：各自撰寫 **5–8 題** fact 題（含 ≥ 2 題 `paraphrase: true`）與 token 題填入 `eval/testset.jsonl`；整合後跑 `eval` 微調參數與各自分擔的說明文件。
- **關鍵踩雷提醒**（詳見 [`.done.VERIFY-log.md`](file:///Users/kuan/Desktop/26FW-Information-Retrieval/HW3/plans/.done.VERIFY-log.md)）：
  1. `DistanceStrategy` 必須從 `langchain_community.vectorstores.utils` 匯入（從 `.vectorstores` 匯入會拿到 kinetica 同名 enum 導致靜默建 L2）；`load_local` 不保存 `distance_strategy`，載入時須再傳一次並加 `allow_dangerous_deserialization=True`。
  2. `charset-normalizer==3.5.2` 須鎖定（影響 bs4 解碼結果）。
  3. Ollama 查詢模式 `num_gpu=0` 與 `qwen3:8b` 可共存；超過 2,048 tokens 的 passage 由 Ollama 預設靜默截斷（不可設 `truncate=false`）。
