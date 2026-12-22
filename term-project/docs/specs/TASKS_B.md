# 成員 B 的 Task

> 跨成員依賴寫成 `T00-03（A）`；拿到之前的替代品見 [CONTRACTS §8](CONTRACTS.md#8-ab-交接表與接合點)。所有 task 另須符合 [AGENTS.md](../../AGENTS.md) 的全域 DoD；每個 DoD 都必須能只用 fixture 與 stub 驗證，需要真實資料的結論另行標注。

## 必做

| ID | 狀態 | 任務 | 依賴 | DoD |
|---|---|---|---|---|
| T05-01 | ✅ | LLM client 抽象（provider-agnostic、重試、速率限制、Mock client）+ 正式磁碟快取 | T00-01（A） | Mock client 可跑完整流程測試；快取 key = hash(model, prompt, params)，測試第二次呼叫 0 次 API；供應商與預算依 D-17 |
| T05-02 | ✅ | Prompt v1 + 批次生成腳本 | T05-01、T01-03（A） | `src/prompts/v1_*.txt` 含版本 id，附設計說明（輸出格式、要求內容），不含任何 test query／qrels（D-18）；批次腳本支援 resume、dry-run（顯示預估呼叫數與成本）、預算上限、失敗清單，以 Mock client 測試可中斷續跑 |
| T05-03 | ✅ | LLM 擴展後處理：raw → 清理 → `analyze()` → 權重 → 正規化 | T05-02、T00-03（A） | fixture 上產出符合 CONTRACTS §3 的 jsonl（總和為 1、含 `analyzer_ver`） |
| T05-04 | ✅ | Composer：`compose(orig, expansion, λ) -> dict`（λ 依方法分開，來自 config） | T00-03（A） | 單元測試：λ=1 回傳 orig；λ=0 回傳 expansion；結果總和為 1 |
| T05-05 | ✅ | Rocchio PRF（自寫）：`expand(query) -> (orig, expansion)`、批次寫出 jsonl、產生 run；`expand` 可供 demo 直接呼叫 | T00-03（A）、T05-04 | fixture 上與手算結果吻合；jsonl 符合 CONTRACTS §3；參數依 D-20 |
| T05-06 | ✅ | RM3（自寫，在團隊引擎上）：使用 `doc_vector`、`collection_stats`；寫出 jsonl、產生 run | T00-03（A）、T05-04 | fixture 上 relevance model 權重與手算吻合；jsonl 符合 CONTRACTS §3；參數依 D-21 |
| T05-07 | ✅ | LLM-QE runner（擴展檔 → composer → `search`）+ 擴展品質人工抽樣 | T05-03、T05-04、T00-04（A） | 在 stub 上產出 `*__llm_v1__*` run，J1 後在真索引上產出；`docs/reports/qe_sample_review.md` 抽查 20 筆：幻覺、洩漏（複述商品名）、離題 |
| T05-08 | ✅ | 不走快取的 LLM 呼叫介面（demo 用）：即時生成 → 後處理 → 寫入 demo 快取 | T05-01、T05-03 | Mock client 測試：只寫入 `output/cache/llm_demo/`，正式快取未被寫入；評估路徑讀取 demo 快取時拋錯 |
| T06-01 | ✅ | 等級映射與二元門檻決策：填寫 `config.toml` 的 `[eval]` 區段並記錄理由 | T00-01（A） | 決策寫入 DECISIONS（D-23）；T01-03（A）的 fixture 測試以此 config 通過 |
| T06-02 | ✅ | 評估包裝（nDCG@10、Recall@100、MAP；aggregate 與 per-query CSV）+ judged@k | T00-04（A） | nDCG@10、Recall@100、MAP 以 ranx 在 fixture 上算出的值為參考答案（依 CONTRACTS §7），不必手算，存入 fixture 並吻合（誤差 ≤ 1e-6）；ranx 未提供的 judged@k 以極小手算案例驗證；輸出符合 CONTRACTS §2；MAP 深度依 D-24 |
| T06-03 | ✅ | 顯著性檢定包裝（paired test + 多重比較校正選項） | T06-02 | 對 fixture 與假 run 有可預期結果；方法依 D-26 |
| T06-04 | ✅ | 結果彙整（runs → `metrics.csv` + Markdown 表） | T06-02 | 新增 run 自動出現在表中 |
| T07-01 | ⏳ | Per-query Δ 表（對 BM25 baseline）+ 贏/輸/平統計圖（長條 + baseline-vs-method 散點） | T06-02 | fixture 上 win/loss/tie 計數正確；ε 依 D-27 由 config 提供；圖含 n 與 ε 註記 |
| T07-02 | ⏳ | Query 特徵抽取 + 分組分析（至少「短 vs. 長」） | T07-01、T01-03（A） | 特徵表 `output/eval/query_features.csv`（長度、含數字、baseline 難度分桶、query_class）；每組 n、平均 Δ、信賴區間；n 過小的組標示警語；fixture 測試 |
| T07-03 | ⏳ | 案例研究產生器（top-k 贏／輸：query、擴展詞與權重、前 5 文件、標籤）→ Markdown | T07-01、T05-03 | fixture 上產出可直接貼進報告的 Markdown |
| T07-04 | ⏳ | `figures` 子命令（以 PR 在 `src/main.py` 註冊） | T07-01、T06-04 | `uv run python src/main.py figures` 可重現全部分析圖 |

## 加分（依 [OVERVIEW](../OVERVIEW.md#加分依優先順序時間不足時從尾端開始刪) 的順序）

| ID | 狀態 | 任務 | 依賴 | DoD |
|---|---|---|---|---|
| T06-05 | ✅ | （#1）Condensed-list 評估：移除未標註文件後重算 | T06-02 | fixture 測試 |
| T07-05 | ⏳ | （#2）擴展詞命中率：擴展詞在相關文件 vs. 非相關 top 文件的出現率 | T07-01、T05-03 | 輸出每 query 與整體統計；fixture 測試 |
| T07-06 | ⏳ | （#3）Oracle 上限：每 query 取 baseline 與各 QE 方法中較佳者 | T07-01 | 報告註明 oracle 使用了標註，僅為上限 |
| T07-07 | ⏳ | （#4）規則式選擇性擴展：規則（來自 T07-02 特徵，可序列化 config）+ selective runner（自既有 run 逐 query 挑選，不重新檢索）+ 閾值掃描 | T07-02、T00-04（A）、T06-02 | 輸出標準 run 檔（fixture 測試）；與 oracle、baseline 並列 |
| T05-12 | ⏳ | （#10）QE 疊在 BM25F 上（⏳ D-22 待共同確認） | T04-03（A）、T02-04（A） | 一組比較結果 |
| T05-09 | ⏳ | （#12）λ 敏感度（三種 QE 方法；不重新生成擴展檔） | T04-03（A）、T05-05、T05-06、T05-07 | 每個 λ 值一個 run；標示為「敏感度分析」 |
| T05-10 | ⏳ | （#16）RM3 參數敏感度（小網格） | T04-03（A）、T05-06 | 標示為「敏感度分析」 |
| T05-11 | ⏳ | （#17）Rocchio 參數敏感度 | T04-03（A）、T05-05 | 標示為「敏感度分析」 |
| T05-13 | ⏳ | （#20）Prompt 變體（keywords-only、pseudo-doc-only）+ 擴展組成消融（keywords／pseudo-doc／both） | T05-02、T04-03（A） | 變體各自生成擴展檔；三組比較表 |
| T05-14 | ⏳ | （#21）LLM-QE + RM3 疊加 | T04-03（A）、T05-06、T05-07 | 一組比較結果 |
| T05-15 | ⏳ | （#22）Pyserini RM3 交叉驗證 | T05-06、T02-06（A） | 擴展詞重疊與 ΔnDCG@10 寫入報告附錄 |
| T06-06 | ✅ | （#23）Bootstrap 信賴區間 | T06-02 | 種子固定、可重現 |
