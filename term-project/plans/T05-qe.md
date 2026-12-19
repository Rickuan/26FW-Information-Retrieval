# T05 查詢擴展 QE（成員 B）

> 任務與 DoD 見 [TASKS_B](../docs/specs/TASKS_B.md)；擴展格式、快取隔離與命名規則見 [CONTRACTS §1.1、§2、§3、§4、§8、§9](../docs/specs/CONTRACTS.md)；引擎介面見 [API](../docs/specs/API.md)；決策見 [DECISIONS](../docs/specs/DECISIONS.md)。
> 程式置於 `src/qe_ir/llm.py`、`src/qe_ir/prf.py`、`src/qe_ir/qe.py`（測試為同目錄 `*.test.py`）；prompt 置於 `src/prompts/v1_*.txt`；人工抽樣報告置於 `docs/reports/qe_sample_review.md`；`qe` 子命令已註冊於 `src/main.py`（如需調整由 PR 處理）。

> [!NOTE]
> 本檔目前為初版草稿，**完整保留尚未討論與拍板的決策／實作細節**（暫超過 130 行上限）；實作完成、push 前再精簡至規範行數內並歸檔為 `.done.T05-qe.md`。

## Task Tracking（狀態：⏳ 待辦 ／ 🚧 進行中 ／ ✅ 完成）

| Task | 項目 | 狀態 | Commit 規劃 / hash |
|---|---|---|---|
| 規劃 | 討論並鎖定 D-17～D-22（寫入 `DECISIONS.md`、`config.toml` `[qe]`/`[llm]`） | ⏳ | 待確認第 0 節後獨立 commit |
| T05-01 | LLM client 抽象（provider-agnostic、重試、速率限制、Mock）+ 正式磁碟快取（`llm.py`） | ⏳ | `feat(llm): add LLM client abstraction, mock, and disk cache` |
| T05-02 | Prompt v1（`src/prompts/v1_*.txt`）+ 批次生成腳本（resume、dry-run、預算上限、失敗清單） | ⏳ | `feat(llm): add prompt v1 and resumable batch generator` |
| T05-03 | LLM 擴展後處理（raw → 清理 → `analyze()` → 權重 → 正規化 jsonl） | ⏳ | `feat(llm): add expansion post-processing and jsonl writer` |
| T05-04 | Composer：`compose(orig, expansion, λ) -> dict`（`qe.py`） | ⏳ | `feat(qe): implement query expansion composer` |
| T05-05 | Rocchio PRF（自寫）：`expand(query)`、批次 jsonl、run 輸出（`prf.py`） | ⏳ | `feat(prf): implement Rocchio PRF expansion and runner` |
| T05-06 | RM3（自寫）：使用 `doc_vector`、`collection_stats`、批次 jsonl、run 輸出（`prf.py`） | ⏳ | `feat(prf): implement RM3 relevance model expansion and runner` |
| T05-07 | LLM-QE runner + `qe` CLI 整合（`qe.py`）+ 20 筆擴展品質人工抽樣（`qe_sample_review.md`） | ⏳ | `feat(qe): add LLM-QE runner, qe CLI, and sample review` |
| T05-08 | Demo 用即時 LLM 介面（不讀寫正式快取，僅寫入 `output/cache/llm_demo/`） | ⏳ | `feat(llm): add live demo client with isolated cache` |
| 加分 | 視第 0 節確認是否納入：`T05-12`（#10）、`T05-09`（#12）、`T05-10`（#16）、`T05-11`（#17）、`T05-13`（#20）、`T05-14`（#21）、`T05-15`（#22） | ⏳ | 依挑選項目各自獨立 commit |
| 收尾 | 精簡規劃檔、歸檔為 `.done.T05-qe.md`、更新 `TASKS_B.md` | ⏳ | 收尾獨立 commit |

## 0. 待討論與拍板事項（開工前確認）

### 0.1 `DECISIONS.md` 中尚未定案的決策（`⏳`）

| 項目 | 負責人 | 預設建議（附理由） | 待確認細節 / 備選方案 |
|---|---|---|---|
| **D-17** LLM 供應商、模型、API key 方式、預算上限、temperature | 成員 B | ✅ **已定**：Google AI Studio（Gemini API Free Tier，免綁卡）透過 `openai` SDK（裝入 `pyproject.toml` `llm` 選配分組，保持 provider-agnostic）呼叫 OpenAI-compatible 端點；`temperature = 0`、`max_budget_usd = 0.0`；API key 走環境變數（`config.local.toml` `[llm] api_key_env`） | 實際 `model` id（Flash-Lite / Flash 級）與 `rate_limit_rpm` 於呼叫前對照 AI Studio Quotas 面板填入 `config.toml` |
| **D-18** Prompt 語言、輸出格式、few-shot 來源 | 成員 B | ✅ **已定**：英文 + 結構化 JSON（`keywords`：8～12 個同義詞/子分類/材質風格詞；`pseudo_doc`：1～2 句客觀商品頁描述）+ **1-shot 跨品類自編電商例子**（非家具，如 `wireless noise cancelling headphones`）；嚴禁包含任何 WANDS 480 個 query 或其 qrels（CONTRACTS §9-5） | 結構化輸出方便日後 `T05-13` 直接從同一份快取做消融，跨品類 1-shot 鎖定格式且零洩漏風險 |
| **D-19** `λ_llm` 預設值 | 成員 B | ✅ **已定**：`λ_llm = 0.5`（`final = 0.5·orig + 0.5·expansion`），`llm_keywords_weight = 0.6`（`keywords` / `pseudo_doc` 各自 `analyze()` 一次並正規化後按 `0.6 / 0.4` 混合） | 主表固定值，敏感度放 `T05-09`；組成消融（`1.0 / 0.0`、`0.0 / 1.0`）放 `T05-13` |
| **D-20** Rocchio 參數 | 成員 B | ✅ **已定**：`fb_docs = 10`、`fb_terms = 20`、`λ_rocchio = 0.6`、`gamma = 0.0`（不做負回饋）、`feedback_model = "bm25"`；文件向量權重採 TF-IDF（`tf · idf`，`idf` 取自 `collection_stats`） | 負權重截為 0 後取 top-20 再正規化；主表固定，敏感度放 `T05-11` |
| **D-21** RM3 參數 | 成員 B | ✅ **已定**：`fb_docs = 10`、`fb_terms = 20`、`λ_rm3 = 0.5`、`feedback_model = "bm25"`；`P(d\|q)` 以 feedback 文件 BM25 分數線性正規化、`P(w\|d)` 採 MLE（`tf / len(d)`） | 加權求和得 RM1 後取 top-20 再正規化；原 query 混合交給 composer `λ_rm3`；敏感度放 `T05-10` |
| **D-22** QE 是否疊在 BM25F 上（`T05-12`） | 共同（A、B） | 屬加分項 #10；若做，需由 A、B 共同確認疊在 `bm25f_a`、`bm25f_b` 或兩者 | 先記錄為待共同確認，不阻塞 `T05-01`～`T05-08` 必做項目 |
| **D-05** 交接產物版控方式 | 共同（A、B） | `output/expansions/` 與 `output/cache/llm/` 進版控 vs. GitHub Release 附件 | 與根目錄 `AGENTS.md` §7.2 衝突，需與 A 確認例外；**定案前所有 `output/` 維持 gitignore**，`output/cache/llm_demo/` 一律不進版控 |

### 0.2 實作與邊界問題（待開工前確認）

| 項目 | 問題說明 | 預設建議（待確認） |
|---|---|---|
| **LLM 擴展後處理權重** | `T05-03` 規定 `raw → 清理 → analyze() → 權重 → 正規化` | ✅ **已定**：`keywords` 與 `pseudo_doc` **分別**呼叫 `api.analyze()` 一次 → 各自以詞頻正規化 → 按 `llm_keywords_weight = 0.6` / `0.4` 混合（若其中一欄為空則用另一欄 100%），方便日後 `T05-13` 消融 |
| **LLM `raw` 清理規則** | LLM 可能輸出 markdown code fence、編號清單（`1. ...`）、說明文字或重複標點 | 清理結構化包裝（如 code fence / JSON 欄位抽取 / 過濾空字串），**不自行斷詞**，最後只對乾淨文字呼叫**一次** `api.analyze()`（避免 Porter 非冪等問題，API.md） |
| **空白擴展 / 無檢索結果** | 例如 query 383（`minnestrista`，在 corpus 中無結果）或 LLM 回傳空文字/全為停用詞時如何處理？ | `expansion` 允許為 `{}`（此情況不違反非負要求，但需與 `CONTRACTS §3`「總和為 1」確認處理方式）：composer 遇到 `expansion == {}` 時退回 `orig`（避免除以 0）；`orig == {}` 時回傳 `{}` 且不輸出檢索結果 |
| **是否排除原 query 詞** | `CONTRACTS §3` 明訂 `expansion` **可以**包含原 query 詞 | 預設保留（不刻意濾除原 query 詞），與 fixture 範例一致；若要比較差異可於報告補充說明 |
| **Rocchio / RM3 負權重與數值穩定** | `api.search()` 不接受負權重，且 `expansion` 權重總和須為 1 | Rocchio 若計算出負權重，先截為 `0.0` 再截斷 `top_n` 並正規化；RM3 若 `sum(scores)` 過大做 log-sum-exp（softmax）或分數正規化防溢位 |
| **快取 key 與 JSON 欄位** | `CONTRACTS §2` 規定 key = `hash(model, prompt, params)`；`§1.1` 建議 dict 排序、權重 6 位小數縮小 diff | 採 `sha256(json.dumps({"model": ..., "prompt": ..., "params": ...}, sort_keys=True))` 作為檔名；快取檔**嚴禁**寫入 API key；寫出 jsonl 時權重四捨五入到 6 位小數（總和容許誤差 `1e-5` 或將尾差補到最大權重詞） |
| **`config.py` `SCHEMA` 策略** | 是否比照 `T06` 不動 `config.py`（負責人 A）？ | ✅ **已定**：維持不動 `config.py`，只改 `config.toml` `[qe]`/`[llm]` 並在 B 模組內 `.get()` 安全回退 |
| **依賴套件管理** | `pyproject.toml` 的 `llm = []` 目前為空 | ✅ **已定**：新增 `openai` 至 `pyproject.toml` 選配分組 `llm`（`uv add --group llm openai`），不影響 core / CI；透過 OpenAI-compatible 端點呼叫 Google AI Studio |
| **加分項範圍與順序** | `T05` 有 7 個加分項（`T05-09`～`T05-15`） | ✅ **已定**：本輪僅做必做 `T05-01`～`T05-08`（達成 J1 / J2）；加分項待必做驗收完再決定是否挑選 |
| **分支與開工位置** | 目前所在分支為 `feat/term-project-T06-eval` | 開始實作 T05 前應先從最新目標分支切出獨立分支（如 `feat/term-project-T05-qe`） |
| **真索引 J1 與抽樣執行時機** | `T05-07` 需在真索引產出 run，並對 20 筆擴展做人工抽樣（`docs/reports/qe_sample_review.md`） | 必做實作皆先以 fixture + stub + Mock LLM 驗證；確認 J1 條件（`T02-02`/`T02-03`/`T02-07` 皆已完成）與 D-17 預算上限後，執行批次生成與真索引 run |

## 1. 整體架構與資料流

```
                     ┌─▶ output/cache/llm/*.json      (正式快取；評估只讀這裡)
Prompt v1 + Queries ─┼─▶ llm.py (LLMClient / Mock)
                     └─▶ output/cache/llm_demo/*.json (demo 即時快取；評估禁止讀取)
                              │
                              ▼ postprocess (清理 → analyze 一次 → 權重 → 截斷 → 正規化)
                     output/expansions/llm__{model}__{prompt_ver}.jsonl

Queries + Engine ──────▶ prf.py (Rocchio / RM3)
  (doc_vector,                │
   collection_stats)          ▼ 截斷 → 正規化（不再呼叫 analyze）
                     output/expansions/{rocchio,rm3}__{variant}.jsonl

expansion jsonl + config λ ──▶ qe.py (compose) ──▶ engine.search() ──▶ runs.write_run()
                                                                         │
                                                                         ▼
                                                       output/runs/*.trec + *.meta.json
```

### 模組職責（對齊 `CONTRACTS §1`）
- **`src/qe_ir/llm.py`**：provider-agnostic LLM client（含重試、速率限制、Mock client）、正式磁碟快取、批次生成（resume / dry-run / 預算上限 / 失敗清單）、擴展後處理、demo 用不走正式快取的即時呼叫介面。
- **`src/qe_ir/prf.py`**：自寫 Rocchio 與 RM3（僅透過 `api.py` 存取 `search`、`doc_vector`、`collection_stats`，**不重複呼叫 `analyze()`**），提供 `expand(query)`（供 demo 直接呼叫）與批次 jsonl 產出。
- **`src/qe_ir/qe.py`**：`compose(orig, expansion, λ)`、各 QE 方法 runner（讀 jsonl → 檢查 `analyzer_ver` → composer → `engine.search()` → `runs.write_run()` + `write_meta()`）、`qe` CLI（`llm-generate`、`rocchio`、`rm3`、`run`）。

### `config.toml` `[qe]` / `[llm]` 建議鍵（待第 0 節確認後寫入）

| 區段.鍵 | 預設建議值 | 用途 |
|---|---|---|
| `qe.expansion_dir` | `"output/expansions"` | 擴展檔目錄（已存在） |
| `qe.feedback_model` | `"bm25"` | Rocchio / RM3 初始檢索模型 |
| `qe.lambda_llm` | `0.5`（✅ D-19） | LLM-QE 原 query 權重 |
| `qe.llm_keywords_weight` | `0.6`（✅ D-19） | LLM JSON 中 `keywords` 權重（`pseudo_doc` 為 `1 - llm_keywords_weight`） |
| `qe.lambda_rocchio` | `0.6`（✅ D-20） | Rocchio 原 query 權重 |
| `qe.rocchio_fb_docs` | `10`（✅ D-20） | Rocchio 回饋文件數 |
| `qe.rocchio_fb_terms` | `20`（✅ D-20） | Rocchio 截斷詞數 |
| `qe.rocchio_gamma` | `0.0`（✅ D-20） | Rocchio 負回饋權重（預設關閉） |
| `qe.lambda_rm3` | `0.5`（✅ D-21） | RM3 原 query 權重 |
| `qe.rm3_fb_docs` | `10`（✅ D-21） | RM3 回饋文件數 |
| `qe.rm3_fb_terms` | `20`（✅ D-21） | RM3 截斷詞數 |
| `qe.llm_cache_dir` | `"output/cache/llm"` | 正式 LLM 快取目錄 |
| `qe.llm_demo_cache_dir` | `"output/cache/llm_demo"` | Demo 即時快取目錄（評估禁讀） |
| `llm.provider` / `llm.model` | `"openai-compat"` / Flash-Lite（✅ D-17） | 透過 `openai` SDK 呼叫 Google AI Studio 相容端點 |
| `llm.base_url` | `"https://generativelanguage.googleapis.com/v1beta/openai/"` | OpenAI-compatible base URL（換 Groq / OpenRouter 只改此鍵） |
| `llm.temperature` | `0.0`（✅ D-17） | 生成溫度 |
| `llm.max_budget_usd` | `0.0`（✅ D-17） | 批次生成預算上限（免費層） |
| `llm.rate_limit_rpm` | ⏳ D-17 | 每分鐘呼叫上限 |
| `llm.max_retries` | `3`（⏳ D-17） | 失敗重試次數 |

> 註：API key **優先讀環境變數**（由 `config.local.toml` 的 `[llm] api_key_env` 指定，預設 `LLM_API_KEY`），若未設定則回退讀 `config.local.toml` 的 `[llm] api_key`（已 gitignore）；**絕不**寫入 `config.toml` 或快取檔。

## 2. 子工項規劃與驗收標準（AC）

### T05-01：LLM client 抽象 + 正式磁碟快取
- 定義統一抽象介面（如 `LLMClient` protocol/ABC），輸入 `(model, prompt, params)`，回傳回應文字與 usage/metadata。
- 實作 `MockLLMClient`（可讀 `fixtures/llm/mock_responses.json` 或傳入固定對照表，支援模擬錯誤/逾時以測重試）。
- 實作正式 HTTP/SDK client（支援指數退避重試與簡單速率限制）。
- 實作磁碟快取：`key = sha256(model, prompt, params)`，讀寫 `output/cache/llm/{key}.json`；評估路徑若傳入 `llm_demo` 路徑直接拋錯（防衛檢查）。
- **AC**：Mock client 可跑完整流程測試；第二次同 key 呼叫時 API 呼叫次數為 0；快取檔不含 API key。

### T05-02：Prompt v1 + 批次生成腳本
- 建立 `src/prompts/v1_*.txt`（內含版本 id 標記），附上設計說明（輸出格式、要求內容、約束）。**嚴禁**放入任何 WANDS test query 或 qrels（D-18）。
- 批次生成支援：
  - `--dry-run`：不實際呼叫 API，列出待呼叫/命中快取筆數與預估 token／成本。
  - 預算上限檢查：預估或累計費用超過 `max_budget_usd` 時立即停止並回報。
  - 斷點續跑（resume）：自動跳過已存在正式快取的 query。
  - 失敗清單：記錄失敗的 `qid` 與原因，供重試或排查。
- **AC**：以 Mock client 測試可模擬中斷後續跑；dry-run 輸出預估呼叫數與成本；超過預算上限會停下。

### T05-03：LLM 擴展後處理
- 讀取正式快取或 `raw` 文字 → 清理格式包裝（code fence、編號等）→ 呼叫 `api.analyze()` **一次** → 計算權重（依第 0.2 節定案規則）→ 截斷（如有設定）→ 正規化總和為 1。
- 產出符合 `CONTRACTS §3` 的 `output/expansions/llm__{model}__{prompt_ver}.jsonl`，含 `qid`、`query`、`method: "llm"`、`orig`、`expansion`、`raw`、`meta`（含 `analyzer_ver`、`params`、`model`、`prompt_ver`、`ts`）。
- **AC**：fixture 上產出的 jsonl 欄位完整、`orig`/`expansion` 非負且各自總和為 1（空擴展依第 0.2 節規則處理）、含正確 `analyzer_ver`。

### T05-04：Composer
- 在 `src/qe_ir/qe.py` 實作 `compose(orig, expansion, lam) -> dict[str, float]`：
  - `final = lam * orig + (1 - lam) * expansion`（以 term 為 key 聯集相加）。
  - 檢核 `0 <= lam <= 1` 及輸入權重非負；處理空 `expansion` / 空 `orig` 邊界。
  - 結果依需要確認是否保證總和為 1（若 `orig` 與 `expansion` 皆總和為 1，則結果自然總和為 1）。
- **AC**：單元測試涵蓋 `λ=1` 回傳 `orig`、`λ=0` 回傳 `expansion`、中間值（如 `0.5`）加總正確與重疊詞合併、總和為 1、負權重拋 `ValueError`。

### T05-05：Rocchio PRF（自寫）
- 在 `src/qe_ir/prf.py` 實作 `RocchioExpander`：
  - `expand(query: str) -> tuple[dict[str, float], dict[str, float]]`：回傳 `(orig, expansion)`，可直接供 Web demo（`T03-01`）呼叫。
  - 透過 `engine.search_text`（或 `search`）取得 `fb_docs` 篇回饋文件；透過 `engine.doc_vector` 與 `engine.collection_stats` 取得索引詞權重（**不**對詞彙再呼叫 `analyze()`）。
  - 負權重截為 0 → 取 top-`fb_terms` → 正規化總和為 1。
- 支援批次產出 `output/expansions/rocchio__{variant}.jsonl` 與對應 run（透過 `qe.py` composer + `runs.write_run`）。
- **AC**：在 fixture 上與極小手算案例吻合；jsonl 符合 `CONTRACTS §3`；參數讀自 config（D-20）。

### T05-06：RM3（自寫）
- 在 `src/qe_ir/prf.py` 實作 `RM3Expander`：
  - `expand(query: str) -> tuple[dict[str, float], dict[str, float]]`。
  - 透過 `engine.search` / `doc_vector` / `collection_stats` 計算 RM1 relevance model（`P(w|R) = Σ_{d ∈ fb_docs} P(w|d) · P(d|q)`；細節依 D-21 確認）。
  - 取 top-`fb_terms` 並正規化總和為 1（原 query 混合交由 composer `λ_rm3` 負責，CONTRACTS §3）。
- 支援批次產出 `output/expansions/rm3__{variant}.jsonl` 與對應 run。
- **AC**：在 fixture 上 relevance model 權重與手算吻合；jsonl 符合 `CONTRACTS §3`；參數讀自 config（D-21）。

### T05-07：LLM-QE runner + 擴展品質人工抽樣
- 在 `src/qe_ir/qe.py` 實作統一 runner（與 `qe` CLI：`llm-generate`、`rocchio`、`rm3`、`run`）：
  - 載入 expansion jsonl 前驗證 `meta.analyzer_ver == api.analyzer_ver()`，不一致則報錯拒絕執行。
  - 禁止讀取 `llm_demo` 路徑；透過 composer + `engine.search()` + `runs.write_run()` / `runs.write_meta()` 產生 run。
- **AC**：在 stub 上產出 `*__llm_v1__*` run 並通過格式檢查；J1 後在真索引上產出正式 run。
- 產出 `docs/reports/qe_sample_review.md`：從正式 LLM 擴展檔抽樣 20 筆，逐筆檢視並標註是否出現「幻覺」、「洩漏（複述商品名）」、「離題」等問題。

### T05-08：Demo 用即時 LLM 呼叫介面
- 在 `src/qe_ir/llm.py` 提供 demo 專用函式：繞過正式快取，即時呼叫 LLM → 執行 `T05-03` 後處理 → **僅寫入** `output/cache/llm_demo/`（回傳 `qid=None` 的結構與結果）。
- 加入快取隔離防呆：任何評估/正式 runner 若指向 `llm_demo` 目錄立即拋出例外（`ValueError`）。
- **AC**：Mock client 測試確認寫入 `output/cache/llm_demo/` 且正式快取未被寫入/更動；評估路徑讀取 demo 快取時拋錯。

### 加分項（`T05-09`～`T05-15`，暫列待討論，順序依 `TASKS_B.md`）
- **T05-12（#10）**：QE 疊在 BM25F 上（⏳ D-22 待與成員 A 共同確認）。
- **T05-09（#12）**：`λ` 敏感度分析（Rocchio / RM3 / LLM，不重產擴展檔，標示「敏感度分析」）。
- **T05-10（#16）**：RM3 參數敏感度小網格（`fb_docs`、`fb_terms`）。
- **T05-11（#17）**：Rocchio 參數敏感度。
- **T05-13（#20）**：Prompt 變體（`keywords-only`、`pseudo-doc-only`）與擴展組成消融（三組比較表）。
- **T05-14（#21）**：LLM-QE + RM3 疊加實驗。
- **T05-15（#22）**：Pyserini RM3 交叉驗證（擴展詞重疊率與 ΔnDCG@10 寫入報告附錄）。
