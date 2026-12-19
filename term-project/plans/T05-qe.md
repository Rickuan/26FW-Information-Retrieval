# T05 查詢擴展 QE（成員 B）

> 任務與 DoD 見 [TASKS_B](../docs/specs/TASKS_B.md)；擴展格式、快取隔離與命名規則見 [CONTRACTS §1.1、§2、§3、§4、§8、§9](../docs/specs/CONTRACTS.md)；引擎介面見 [API](../docs/specs/API.md)；決策見 [DECISIONS](../docs/specs/DECISIONS.md)；參數見 [config.toml](../config.toml)。
> 程式置於 `src/qe_ir/llm.py`、`src/qe_ir/prf.py`、`src/qe_ir/qe.py`（測試為同目錄 `*.test.py`）；prompt 置於 `src/prompts/v1_qe_expand.txt`；人工抽樣報告置於 `docs/reports/qe_sample_review.md`；`qe` 子命令已註冊於 `src/main.py`。

## Task Tracking（狀態：⏳ 待辦 ／ 🚧 進行中 ／ ✅ 完成）

| Task | 項目 | 狀態 | Commit 規劃 / hash |
|---|---|---|---|
| 規劃 | 鎖定 D-17～D-21（寫入 `DECISIONS.md`、`config.toml` `[qe]`/`[llm]`） | ✅ | `c70cfeb`、`7b6cdf6`、`e8ecdaf`（`model=gemini-3.5-flash-lite`、`rate_limit_rpm=12`） |
| T05-01 | LLM client 抽象（provider-agnostic、重試、速率限制、Mock）+ 正式磁碟快取（`llm.py`） | ✅ | `c025759`、`18c5f6b` |
| T05-02 | Prompt v1（`src/prompts/v1_qe_expand.txt`）+ 批次生成（resume、dry-run、預算上限、失敗清單） | ✅ | `9aa0422` |
| T05-03 | LLM 擴展後處理（raw → 清理 → `analyze()` 一次 → 權重 → 正規化 jsonl） | ✅ | `e1eadcb` |
| T05-04 | Composer：`compose(orig, expansion, λ) -> dict`（`qe.py`） | ✅ | `fc6ac79` |
| T05-05 | Rocchio PRF（自寫）：`expand(query)`、批次 jsonl、run 輸出（`prf.py`） | ✅ | `d15e585`（WANDS 真索引 expansion & run 已產出） |
| T05-06 | RM3（自寫）：使用 `doc_vector`、`collection_stats`、批次 jsonl、run 輸出（`prf.py`） | ✅ | `9d32168`（WANDS 真索引 expansion & run 已產出） |
| T05-07 | LLM-QE runner + `qe` CLI 整合（`qe.py`）+ 20 筆擴展品質人工抽樣（`qe_sample_review.md`） | ✅ | `e54310f`、`c716fb4`（480/480 LLM 生成、run 檔與 20 筆抽樣報告完成） |
| T05-08 | Demo 用即時 LLM 介面（不讀寫正式快取，僅寫入 `output/cache/llm_demo/`） | ✅ | `6eebe2f` |
| 加分 | 必做驗收後再評估是否納入：`T05-12`（#10）、`T05-09`（#12）、`T05-10`（#16）、`T05-11`（#17）、`T05-13`（#20）、`T05-14`（#21）、`T05-15`（#22） | ⏳ | 依挑選項目各自獨立 commit |
| 收尾 | 歸檔為 `.done.T05-qe.md`、更新 `TASKS_B.md` | ⏳ | 收尾獨立 commit |

## 0. 決策摘要與待定事項

- **已鎖定決策**：D-17～D-21 已正式寫入 [DECISIONS.md](../docs/specs/DECISIONS.md) 與 [config.toml](../config.toml) `[qe]`/`[llm]`（維持不動 `config.py` `SCHEMA`，模組內以 `.get()` 安全回退；`openai` 裝於 `pyproject.toml` `llm` 選配分組）。
- **尚未定案**：
  - **D-22**（共同）：QE 是否疊在 BM25F 上（`T05-12`），不阻塞必做工項。
  - **D-05**（共同）：`output/expansions/` 與 `output/cache/llm/` 交接產物版控方式；定案前所有 `output/` 維持 gitignore，`output/cache/llm_demo/` 一律不進版控。
- **實作與執行留意事項**：
  - `gemini-3.5-flash-lite` Free Tier 配額為 RPM 15 / TPM 250k / **RPD 500**；以 `rate_limit_rpm = 12` 完成 480 筆正式生成（含 smoke test 共 481/500），後續後處理與重跑直接讀 `output/cache/llm/` 不再呼叫 API。
  - 空白擴展允許為 `{}`，composer 遇空 `expansion` 退回 `orig`、遇空 `orig` 回傳 `{}`；擴展檔權重保留原 query 詞並四捨五入至 6 位小數，尾差補至最大權重詞。
  - API key 優先讀 `config.local.toml` `[llm].api_key_env` 指定的環境變數，未設則回退 `[llm].api_key`（不入版控）；快取檔嚴禁寫入 API key。

## 1. 整體架構與資料流

```
                     ┌─▶ output/cache/llm/*.json      (正式快取；評估只讀這裡)
Prompt v1 + Queries ─┼─▶ llm.py (LLMClient / Mock)
                     └─▶ output/cache/llm_demo/*.json (demo 即時快取；評估禁止讀取)
                              │
                              ▼ postprocess (清理 → analyze 一次 → 0.6/0.4 混合 → 正規化)
                     output/expansions/llm__{model}__{prompt_ver}.jsonl

Queries + Engine ──────▶ prf.py (Rocchio / RM3)
  (doc_vector,                │
   collection_stats)          ▼ 截斷 top-N → 正規化（不再呼叫 analyze）
                     output/expansions/{rocchio,rm3}__{variant}.jsonl

expansion jsonl + config λ ──▶ qe.py (compose) ──▶ engine.search() ──▶ runs.write_run()
                                                                         │
                                                                         ▼
                                                       output/runs/*.trec + *.meta.json
```

- **`src/qe_ir/llm.py`**：provider-agnostic `LLMClient`、`MockLLMClient`、`OpenAICompatClient`、`CachedLLMClient`（重試＋RPM 限速＋正式磁碟快取）、批次生成（resume / dry-run / 預算上限 / 失敗清單）、JSON 後處理與 JSONL 輸出、demo 專用隔離呼叫介面。
- **`src/qe_ir/prf.py`**：自寫 `RocchioExpander` 與 `RM3Expander`（只透過 `api.py` 存取索引，不重複呼叫 `analyze()`），提供 `expand(query)` 與 `expand_batch()`。
- **`src/qe_ir/qe.py`**：`compose(orig, expansion, lam)`、`load_expansions_jsonl`（檢查 `analyzer_ver` 並封鎖 `llm_demo`）、`run_qe()`、`qe` CLI（`llm-generate`、`rocchio`、`rm3`、`run`）。

## 2. 子工項狀態與驗收結果（AC）

### 已完成（單元測試 25/25 PASS）
- **T05-01**：`LLMClient` 抽象、`MockLLMClient`、`OpenAICompatClient`、`DiskCache`（`sha256(model, prompt, params)`、阻擋 `llm_demo`、不含 API key）、指數退避重試與 RPM 限速。
- **T05-02**：`src/prompts/v1_qe_expand.txt`（英文結構化 JSON、1-shot 跨品類電商例子、零 WANDS 洩漏）與 `generate_batch`（`--dry-run`、resume、預算上限、失敗清單）。
- **T05-03**：`parse_llm_raw`（清理 code fence / JSON 抽取）、`keywords` / `pseudo_doc` 各呼叫 `api.analyze()` 一次後按 `0.6 / 0.4` 混合正規化、寫出符合 `CONTRACTS §3` 的 JSONL。
- **T05-04**：`compose(orig, expansion, lam)` 邊界檢查、空分布退回、重疊詞合併與非負驗證。
- **T05-05 / T05-06**：Rocchio（TF-IDF、負權重截 0）與 RM3（BM25 線性正規化 `P(d|q)` × MLE `P(w|d)`）通過手算與 fixture 契約測試，並已在 WANDS 真索引產出：
  - `output/expansions/rocchio__d10_t20.jsonl` → `output/runs/wands__bm25__rocchio__lam06.trec`
  - `output/expansions/rm3__d10_t20.jsonl` → `output/runs/wands__bm25__rm3__lam05.trec`
- **T05-08**：`expand_query_live_for_demo` 繞過正式快取、僅寫入 `output/cache/llm_demo/`、回傳 `qid=None`。

### 已完成（T05-07）
- 已完成 480/480 正式 LLM 生成（`failed=0`，耗時 `41m58s`），產出 `output/expansions/llm__gemini-3.5-flash-lite__v1.jsonl`（686 KB，479/480 標準 JSON，1 筆 `qid=105` fallback 正常解析）與 `output/runs/wands__bm25__llm_v1__lam05.trec` + `.meta.json`。
- 已完成 20 筆隨機抽樣人工檢視（`seed=42`），見 [qe_sample_review.md](../docs/reports/qe_sample_review.md)：18/20 品質良好、1/20 離題（`qid=352` `amarillo`）、1/20 領域不符（`qid=383` `minnestrista`，corpus 原無結果）、0/20 幻覺與疑似複述商品名。

### 加分項索引（暫列，依 `TASKS_B.md`）
- `T05-12`（#10）QE 疊 BM25F（⏳ D-22）、`T05-09`（#12）`λ` 敏感度、`T05-10`（#16）RM3 網格、`T05-11`（#17）Rocchio 敏感度、`T05-13`（#20）Prompt 消融、`T05-14`（#21）LLM-QE + RM3、`T05-15`（#22）Pyserini RM3 交叉驗證。
