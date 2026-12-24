# 成員 A 的 Task

> 跨成員依賴寫成 `T05-05（B）`；拿到之前的替代品見 [CONTRACTS §8](CONTRACTS.md#8-ab-交接表與接合點)。所有 task 另須符合 [AGENTS.md](../../AGENTS.md) 的全域 DoD。狀態：✅ 完成／⏳ 未完成／❌ 放棄，附 DECISIONS 編號或報告；各 epic 的實作紀錄見 `plans/.done.*`；每個 DoD 都必須能只用 fixture 與 stub 驗證，需要真實資料的結論另行標注。

## 必做

| ID | 狀態 | 任務 | 依賴 | DoD |
|---|---|---|---|---|
| T00-01 | ✅（CONTRACTS §1、D-04、D-46） | 專案骨架與環境：目錄、`.gitignore`、`pyproject.toml` + `uv.lock`（依賴分組 core/verify/llm/web/dev）、`src/main.py` 子命令註冊表、`env` 子命令、config 載入器、`config.toml` 與 `config.local.toml.example`、README stub | — | 目錄與檔案負責人表依 CONTRACTS §1；`.gitignore` 依 CONTRACTS §1.1（D-05 定案前 `output/` 全部 ignore；`config.local.toml` 一律 ignore）；全新 venv `uv sync` 後所有 `*.test.py` 可逐檔 `uv run python` 執行（匯入方式依 CONTRACTS §1.2）；`uv run python src/main.py --help` 列出 CONTRACTS §1.3 全部子命令，未實作者呼叫時回報「尚未實作」；`uv run python src/main.py env` 在兩位成員機器輸出 PASS/WARN/FAIL（Python 版本、RAM、磁碟；Java 與 pyserini 只在 verify 分組下檢查，缺少時 WARN）；config 載入器（`config.toml` + `config.local.toml` 逐鍵覆寫）單元測試涵蓋缺欄位、型別錯誤與覆寫合併 |
| T00-02 | ✅（[fixtures/README](../../fixtures/README.md)） | Fixture 資料 + 極小手算案例 | T00-01 | 依 CONTRACTS §7 提供 10 篇分欄位文件、4 query、qrels；外加 2～3 個極小手算案例（例如一篇文件、一個詞；使用 CONTRACTS §6 固定值），用來驗證 T00-03 stub 的公式寫對了；`fixtures/README.md` 說明 fixture 內容與手算過程；`qe_ir.core.testing` 依 `[paths] fixtures_dir` 提供 fixture 路徑 |
| T00-03 | ✅（[API.md](API.md)、D-30） | **介面文件 `docs/specs/API.md` + fixture 上可執行的 stub 引擎**（暴力法實作 CONTRACTS §5 全部介面；直接照 CONTRACTS §6 公式以迴圈計算，作為 VSM、BM25、BM25F-a、BM25F-b 的參考實作）+ 介面契約測試。**A 的第一個交付物** | T00-02 | 契約測試在 stub 上通過；stub 的四個 model 在 T00-02 的極小手算案例上吻合（誤差 ≤ 1e-6）；成員 B 可只靠 stub 開發 QE；同一組契約測試之後必須在真引擎上通過（T02-05） |
| T00-04 | ✅（CONTRACTS §2、§5；D-30） | Run I/O + run metadata | T00-02 | TREC run 讀寫與格式驗證，排序規則依 CONTRACTS §5；每個 run 旁有 `.meta.json`，欄位依 CONTRACTS §2；fixture 測試驗證兩者 |
| T01-01 | ✅（[data_report](../reports/data_report.md)、D-08） | WANDS 取得（手動下載）與 schema 探查 | T00-01 | 原始檔手動下載至 `dataset/raw/`（作法見 [DATA.md](DATA.md)）；來源 URL、commit hash、授權、引用格式填入 [DATA.md](DATA.md)；探查程式可重跑；`docs/reports/data_report.md` 記錄分隔符號、編碼、欄位、列數、缺值、features 分隔字元、label 分布，並與 DATA.md 預期 schema 逐項比對；有差異 → 停下回報 |
| T01-02 | ✅（D-09） | Corpus builder（分欄位 + 串接欄位） | T01-01 | 產出符合 CONTRACTS §2 Corpus 契約；契約測試在 fixture 上通過 |
| T01-03 | ✅（D-23） | Queries 與 qrels writer | T01-01、T06-01（B） | queries.tsv 保留 query_class（若存在）；qrels **僅機械式轉檔**，label→grade 映射讀自 `config.toml` 的 `[eval]` 區段；fixture 測試替換映射後輸出隨之改變；兩者契約測試通過 |
| T01-04 | ✅（D-31） | 資料驗證器與統計 | T01-02、T01-03 | 驗證 id 唯一、qrels docid ∈ corpus、每 query ≥1 相關（不符時只警告）、空文字、評估用 expansion 檔 qid 非 null；fixture 正反例測試通過；在 WANDS 上通過；`data stats` 輸出統計 CSV（query 長度、相關文件數／query、各欄位長度），可在 fixture 上產出；圖表在撰寫報告時製作 |
| T02-01 | ✅（D-10） | **`analyze()`**（設定由 config；stemming 可開關；輸出 `analyzer_ver`） | T00-01 | 單元測試；相同設定 hash 相同、不同設定 hash 不同；細節依 D-10 |
| T02-02 | ✅（D-32） | 索引建構：分欄位 inverted index + 串接索引 + forward index + `doc_vector()` + `collection_stats()` + 序列化 | T02-01、T01-02 | fixture 上 df/tf、`doc_vector`、`collection_stats` 與 stub 一致；序列化 round-trip 測試通過；記錄 `analyzer_ver`；通過 T00-03 契約測試中的對應項目 |
| T02-03 | ✅（D-13、D-33） | **BM25 baseline（串接欄位）+ `search()` + top-1000 run 輸出** | T00-04、T02-02、T01-03 | fixture 上分數與 stub 一致（誤差 ≤ 1e-6）；結果決定性；idf 公式與統計來源記入 D-13；在 WANDS 上產出 `wands__bm25__none__base`；真實資料上的 Pyserini 比對見 T02-06 |
| T02-04 | ✅（D-13） | TF-IDF VSM + BM25F-a + BM25F-b | T02-03 | **三個模型分別**驗證 fixture 上分數與 stub 一致（誤差 ≤ 1e-6）；VSM 權重方案記入 DECISIONS |
| T02-05 | ✅（[API.md](API.md) 契約測試在正式引擎上通過） | `search_text()` + `explain()` | T02-03、T02-04 | 對四種 model，fixture 上 `search` 分數與 stub 一致（誤差 ≤ 1e-6），且 `explain` 各項加總 = `search` 分數（fixture 測試）；真引擎通過 T00-03 全部契約測試 |
| T02-06 | ✅（D-14、D-15） | Pyserini 驗證：pretokenized 索引建構 + 比對 | T02-01、T02-03 | fixture 上可建索引並查詢（k1、b 同 CONTRACTS §6）；產出 `output/eval/verify/pyserini_compare.csv`（CONTRACTS §9-2 的指標）；WANDS 結果與差異來源寫入 DECISIONS，明示是否達 D-15 門檻 |
| T02-07 | ✅（D-34） | **Baseline 健全性檢查**（對照 T02-06 與 ranx） | T02-03、T02-06 | 腳本在 fixture 上可跑通；WANDS 結論寫入 DECISIONS；異常即停 |
| T03-01 | ✅（D-29、D-37；D-43～D-45：demo 快取、預設即時 LLM、第二欄可切換 Rocchio／RM3） | Web demo 核心：輸入 query，依 config 欄位清單並排（預設三欄：BM25／BM25F-b〔欄內切換〕、Rocchio、LLM）；跨欄名次；WANDS query 下拉選單 + 標註圓點 + 各欄 nDCG@10（原 T03-02）；即時 LLM | T02-05、T05-05（B）、T05-08（B）、T06-02（B） | 依 config 欄位清單並排顯示（預設三欄：BM25／BM25F-b 在第一欄內以下拉選單切換、預設 BM25；Rocchio、LLM 以 BM25 計分），每張卡片展開後顯示它在其他（目前顯示的）欄的名次；WANDS query 下拉選單、卡片標題前的標註圓點（🟢 Exact／🟠 Partial／🔴 Irrelevant／⚪ 未標註）與各欄 nDCG@10（以 B 的評估工具計算），fixture query 上標註與 nDCG@10 正確；以 fixture 索引 + 假 expansion jsonl + stub `expand()` + Mock LLM client 本機啟動，`streamlit.testing`（`AppTest`）smoke test 通過；480 個 WANDS query 的 LLM 欄讀正式快取；非 WANDS query 觸發即時呼叫並只寫入 demo 快取，正式快取未被寫入（CONTRACTS §9-7）；即時 LLM 失敗或逾時只影響 LLM 欄並顯示錯誤，不寫入任何快取；框架依 D-29（Streamlit）；`uv run python src/main.py demo` 啟動 |
| T04-01 | ✅（D-35、D-36、D-40；[rank_models](../reports/rank_models.md)） | 排序模型比較主表（VSM、BM25、BM25F-a、BM25F-b）+ 顯著性 | T02-04、T06-02（B）、T06-03（B） | 表可由指令重生；B 的工具完成前以 ranx 替代；`verify.py` 交給 ranx 前依 `api.sort_key` 排序（D-36），並重算 D-15、D-34 寫入 DECISIONS |
| T04-02 | ✅（[experiments](../reports/experiments.md)、D-35） | 實驗登錄表自動產生（run → config → git hash → `analyzer_ver` → 指標） | T00-04、T06-04（B） | `docs/reports/experiments.md` 可由 fixture run 與假 `metrics.csv` 重生 |

## 加分（依 [OVERVIEW](../OVERVIEW.md#加分依優先順序時間不足時從尾端開始刪) 的順序）

| ID | 狀態 | 任務 | 依賴 | DoD |
|---|---|---|---|---|
| T04-03 | ✅（`run --grid`；[T04 計畫](../../plans/.done.T04-experiments.md)） | （#5）實驗網格執行器：`config.toml` 的 `[[experiments]]` 列舉 runs，已存在則跳過（`run --grid` 子命令） | T00-04 | fixture 上重跑不重複計算 |
| T04-04 | ✅（[efficiency](../reports/efficiency.md)、D-06） | （#6）效率：索引大小、建索引時間、query 延遲 p50/p95 | T02-02、T02-03 | 產出 `output/eval/efficiency.csv`；fixture 上可跑 |
| T04-05 | ✅（[rank_ablation](../reports/rank_ablation.md)） | （#7）欄位消融：固定權重下逐一移除欄位 | T04-03、T04-01 | 每個消融一個 run |
| ~~T04-06~~ | ❌ 放棄（D-38） | （#8）**放棄**（2026-12-23，D-38）：5-fold CV：欄位權重在訓練 fold 選，在保留 fold 評估 | — | — |
| ~~T04-07~~ | ❌ 放棄（D-38） | （#9）**放棄**（2026-12-23，D-38）：Stemming 消融：不同 `analyzer_ver` 各建索引 | — | — |
| ~~T03-02~~ | ✅ 併入 T03-01 | （#11）**已併入必做 T03-01**（2026-12-22）：WANDS query 下拉選單 + 標註 + 各欄 nDCG@10 | — | 見 T03-01 |
| T03-03 | ✅（[T03 計畫](../../plans/.done.T03-demo.md) 第 6 步） | （#13）Demo：原 query 詞與擴展詞不同顏色高亮，並列出權重 | T03-01 | 高亮詞來自 `analyze()`；fixture 測試 |
| T03-04 | ✅（[T03 計畫](../../plans/.done.T03-demo.md) 第 5 步） | （#14）Demo：點商品顯示 `explain()` 分數拆解 | T03-01、T02-05 | 拆解加總 = 顯示分數 |
| T04-08 | ✅（D-39、[k1_sensitivity](../reports/k1_sensitivity.md)） | （#15）BM25F-a 的 k1 一維敏感度（2026-12-23 縮小範圍，D-38）：檢驗 BM25F-a 不如 BM25F-b 是否因為 k1 未針對它調整 | T04-03、T02-04 | 只掃 bm25f_a 的 k1（b 與欄位權重固定）；標示為「敏感度分析」，不改主表；`rank-report k1-sweep` 可重生（fixture 上可跑），結果見 [k1_sensitivity.md](../reports/k1_sensitivity.md) |
| T03-05 | ✅（由 T03-01 的欄位清單涵蓋） | （#18）Demo：BM25F 欄或切換——**由欄位清單涵蓋**（2026-12-22）：T03-01 的 `[demo] columns` 預設第一欄即可切換 BM25／BM25F-b | T03-01、T02-04 | 隨 T03-01 完成 |
| ~~T03-06~~ | ❌ 放棄（D-38） | （#19）**放棄**（2026-12-23，D-38；原 2026-12-22 暫緩）：Demo：查詢延遲顯示 | — | — |
