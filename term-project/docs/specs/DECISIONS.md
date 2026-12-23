# 決策

> 公式與參數的完整定義只寫在 [CONTRACTS](CONTRACTS.md)；本檔只記錄值、理由與狀態。
> 狀態：✅ 已定案；⏳ 待定（附預設建議）。待定項目由誰決定，見 [AGENTS.md](../../AGENTS.md) 開工前第 3 步。

## 決策表

| ID | 問題 | 決策或預設建議 | 狀態 | 阻塞的 task |
|---|---|---|---|---|
| D-01 | 專案範圍 | 必做全部完成；加分依 [OVERVIEW](../OVERVIEW.md) 的優先順序挑選 | ✅ | 全部 |
| D-02 | 分工與 review 流程 | 依三個 TASKS 檔與 [CONTRACTS §8](CONTRACTS.md#8-ab-交接表與接合點)；`src/` 每個檔案唯一負責人（[CONTRACTS §1](CONTRACTS.md#1-目錄結構)）；PR 由另一位成員 review | ✅ | 全部 |
| D-03 | 測試框架、位置、命名與匯入方式 | 見 [CONTRACTS §1.2](CONTRACTS.md#12-測試規則) | ✅ | 全部 |
| D-04 | 目錄結構、設定檔、入口與輸出目錄 | 以 HW3 為範本：程式只放 `src/`（入口 `src/main.py` + 平放的 `src/qe_ir/`）；無 Makefile、`scripts/`、`notebooks/`、`tests/`；`config.toml`（含實驗網格 `[[experiments]]`）+ 不進版控的 `config.local.toml`（範例檔 `config.local.toml.example`）；fixture 放 `fixtures/`；原始資料放 `dataset/raw/`（手動下載），衍生產物放 `output/`（[CONTRACTS §1](CONTRACTS.md#1-目錄結構)） | ✅ | T00-01 |
| D-05 | 交接產物（`output/expansions/`、`output/cache/llm/`）的版控與交接方式 | 建議兩目錄進版控（估計必做約 4–5 MB），其餘 `output/` 仍 ignore；備案為 GitHub Release 附件。與根目錄 `AGENTS.md` §7.2 衝突，需確認例外。`output/cache/llm_demo/` 一律不進版控（[CONTRACTS §1.1](CONTRACTS.md#11-交接產物的版控)） | ⏳ | T00-01、T03-01、T08-02 |
| D-06 | 運算資源（RAM、磁碟）、Python 版本 | 僅 CPU；效率數字附 CPU 型號、RAM、Python 版本，不跨機器比較 | ✅ | T04-04 |
| D-07 | 報告語言、格式與交付規範 | 依課程規定 | ⏳ | T08-01、T08-04 |
| D-08 | 資料授權與引用（WANDS） | MIT License；來源 commit、引用格式記錄於 [DATA.md](DATA.md) | ✅ | T01-01 |
| D-09 | 文件欄位組成 | 分欄位 name、class、category（保留 `/` 分層）、description、features，外加串接欄位 `contents`（依 T01-01 確認欄位存在）；T01 的處理規則見決策紀錄 2026-12-15 | ✅ | T01-02 |
| D-10 | `analyze()` 細節（tokenizer、stemmer、停用詞、大小寫、`/` 與 `:` 的處理） | 去重音、小寫；數字後的英寸／英尺寫法轉為 `inch`／`foot`；數字與固定清單的單位拆開；連字號、`/`、`\|`、`:` 為分隔；nltk 英文停用詞；Porter（可關）；規則見 [plans/.done.T02-ranking.md](../../plans/.done.T02-ranking.md) §1（決策紀錄 2026-12-15） | ✅ | T02-01 |
| D-11 | BM25 的 k1、b | k1=1.2、b=0.75（[CONTRACTS §6](CONTRACTS.md#6-排序模型定義)） | ✅ | T00-02、T02-03、T02-06 |
| D-12 | 欄位權重 | name 3、class 2、category 2、features 1、description 1（[CONTRACTS §6](CONTRACTS.md#6-排序模型定義)） | ✅ | T00-02、T02-04 |
| D-13 | BM25F 兩種變體的定義；idf；VSM 權重方案 | 依 [CONTRACTS §6](CONTRACTS.md#6-排序模型定義)，b_f = b；BM25 類 idf = ln(1 + (N − df + 0.5)/(df + 0.5))，df 與 N 取自 contents；VSM 為文件端 ltc、query 端乘 idf（見決策紀錄 2026-12-11） | ✅ | T00-03、T02-03、T02-04 |
| D-14 | Pyserini／Java 的用途與安裝 | 只用於 BM25 驗證與選配的 RM3 交叉驗證；JDK 21，由成員 A 在本機安裝；Pyserini 只在本機安裝（verify 分組），安裝困難時改為直接呼叫 Anserini jar | ✅ | T02-06 |
| D-15 | Pyserini 比對的門檻 | WANDS 480 query 平均：top-10／top-100 重疊率 ≥ 0.90、Kendall τ ≥ 0.80、\|ΔnDCG@10\| ≤ 0.01；同分文件先以相同規則排序；未達門檻時停下調查並回報，不自動判定失敗（決策紀錄 2026-12-15） | ✅ | T02-06、T02-07 |
| D-16 | 5-fold CV 的 fold 切分方式與 seed | 隨機切分；seed 取 `[output] seed`（42）；query 366 照常分配 | ✅ | T04-06 |
| D-17 | LLM 供應商、模型、API key 提供方式、預算上限、temperature | Google AI Studio（Gemini API Free Tier）透過 `openai` SDK（`llm` 選配分組）呼叫 OpenAI-compatible 端點；`temperature = 0`、`max_budget_usd = 0.0`；API key 走環境變數（`config.local.toml` `[llm] api_key_env`） | ✅ | T05-01、T05-02 |
| D-18 | Prompt 語言與輸出格式；few-shot 來源 | 英文 + 結構化 JSON（`keywords` 8～12 詞、`pseudo_doc` 1～2 句）+ 1-shot 跨品類自編電商例子（非家具）；嚴禁使用任何 WANDS 480 query 或 qrels | ✅ | T05-02 |
| D-19 | λ_llm 預設值 | `lambda_llm = 0.5`、`llm_keywords_weight = 0.6`（`keywords` / `pseudo_doc` 各自 `analyze()` 一次並正規化後按 `0.6 / 0.4` 混合） | ✅ | T05-04、T05-07、T05-09 |
| D-20 | Rocchio 參數（回饋文件數、擴展詞數、λ_rocchio 等） | `fb_docs = 10`、`fb_terms = 20`、`lambda_rocchio = 0.6`、`gamma = 0.0`、`feedback_model = "bm25"`；文件向量權重採 `tf · idf` | ✅ | T05-05 |
| D-21 | RM3 參數（fb_docs、fb_terms、λ_rm3） | `fb_docs = 10`、`fb_terms = 20`、`lambda_rm3 = 0.5`、`feedback_model = "bm25"`；`P(d\|q)` 以 feedback BM25 分數線性正規化、`P(w\|d)` 採 MLE | ✅ | T05-06 |
| D-22 | QE 是否疊在 BM25F 上 | 由 A、B 共同決定是否做；若做，由 B 執行 | ⏳ | T05-12 |
| D-23 | 分級映射與二元門檻；qrels 去重；無相關文件的 query | 預設值，可在 config 修改：映射見 [CONTRACTS §10](CONTRACTS.md#10-評估協議)；去重取最高 grade；query 366 照實保留（決策紀錄 2026-12-15） | ✅（預設值） | T06-01、T01-03、T01-04、T06-02 |
| D-24 | 指標集合與 MAP 截斷深度 | nDCG@10、Recall@100、MAP、judged@10；`map_depth = 1000`（與 run 深度一致） | ✅ | T06-02 |
| D-25 | 切分策略 | 見 [CONTRACTS §10](CONTRACTS.md#10-評估協議) | ✅ | T06、T04-06 |
| D-26 | 顯著性檢定方法、α、多重比較校正 | `sig_test = "ttest"`（支援 `"fisher"`）、`alpha = 0.05`、`mtc_method = "holm"`（支援 `"none"`） | ✅ | T06-03 |
| D-27 | 贏/輸/平門檻 ε | `win_tie_epsilon = 0.01`（`\|Δ nDCG@10\| < ε` 視為平） | ✅ | T07-01 |
| D-28 | Demo 是否即時呼叫 LLM | 允許，僅限 demo（[CONTRACTS §9](CONTRACTS.md#9-技術注意事項) 第 7 點） | ✅ | T03-01、T05-08 |
| D-29 | Web demo 框架 | Streamlit（`web` 分組，並列入 `[tool.uv] default-groups`）；原生元件做多欄並排、展開看分數拆解、下拉選單；測試用 `streamlit.testing.v1.AppTest`；不需要 `src/templates/`（見決策紀錄 2026-12-22） | ✅ | T03-01 |
| D-30 | CONTRACTS 與 API.md 的分工；run 檔深度 | 介面簽名與屬性名稱只寫在 [API.md](API.md)，CONTRACTS §5 只留原則；run 檔每個 query 最多 1000 筆、只輸出分數 > 0 的文件 | ✅ | — |
| D-31 | T01 的輸出範圍 | `data stats` 只輸出 CSV，不畫圖、不加 matplotlib；不產生 `build_meta.json`，真實資料的數字寫進 `docs/reports/data_report.md` | ✅ | T01-04 |
| D-32 | T02 新增依賴與分組 | numpy → core；pyserini → verify（只在本機安裝）；ranx → dev（CI 會安裝） | ✅ | T02-02、T02-06、T02-07 |
| D-33 | API.md 新增 `open_engine("index")` | 只新增 kind，簽名不變；`corpus_path` 為 None 時載入磁碟索引，有給時在記憶體中建索引 | ✅ | T02-03 |
| D-34 | BM25 baseline 健全性檢查（T02-07） | 通過，baseline 可作為 QE 實驗的比較基準（J1 的條件之一）；結論見決策紀錄 2026-12-15 | ✅ | T02-07、J1 |
| D-35 | T04 排序實驗的呈現方式 | 主表檢定 nDCG@10、Recall@100、MAP（各一個 Holm family），judged@10 不檢定；condensed-list 只作表下對照列；表格產物登記於 [CONTRACTS §2](CONTRACTS.md#2-資料契約)；`docs/reports/experiments.md` 進版控（見決策紀錄 2026-12-19） | ✅ | T04-01、T04-02、T04-08 |
| D-36 | 評估時的同分排序 | 全系統只用一套同分規則 `api.sort_key`：交給 ranx 前一律先依它排序；修正後重算 D-15、D-34 與所有指標（見決策紀錄 2026-12-19） | ✅ A 端（`verify.py`）與 B 端（`evaluate.py`）皆已修正 | T04-01、T06-02 |
| D-37 | API.md 新增 `engine.doc(docid)` | 回傳商品在 corpus.jsonl 的原始欄位（`id` 與五個欄位，不含 `contents`），僅供顯示；未知 docid → `KeyError`；正式引擎第一次呼叫時讀入索引 meta 記錄的 corpus 並比對 sha256，不符 → `RuntimeError`；CONTRACTS §5-1 不改（見決策紀錄 2026-12-22） | ✅ | T03-01 |
| D-38 | 加分項範圍調整 | 放棄 T04-06、T04-07、T03-06、T04 計畫的檢查 7 與完整 RQ3 分析（RQ3 改在報告中精簡處理）；T04-08 只做 bm25f_a 的 k1 一維掃描（見決策紀錄 2026-12-23） | ✅ | T04-06、T04-07、T04-08、T03-06 |

## 決策紀錄

> 之後的決策由 agent 依此格式追加於表尾。

| 日期 | ID | 決策 | 理由 |
|---|---|---|---|
| 2026-12-10 | D-01 | 必做 = proposal 承諾內容；其餘為依序排列的加分項 | 對齊已繳交的 proposal |
| 2026-12-10 | D-02 | 成員 A：資料解析、索引與 BM25F 排序、網頁介面；成員 B：查詢擴展、評估資料集建立、分析；PR 由另一位成員 review | 團隊分工協議 |
| 2026-12-10 | D-03 | unittest + `[filename].test.py` 鄰近被測模組，逐檔 `uv run python` 執行；不用 pytest、不用 conftest；helper 放 `qe_ir.testing`；`qe_ir` 可編輯安裝、不改 `sys.path`；fixture 放 `tests/fixtures/`；`term-project/` 有自己的 `pyproject.toml` 與 `uv.lock` | 依根目錄 `AGENTS.md` 並沿用 HW1～HW3 與 repo CI 的執行方式 |
| 2026-12-10 | D-04 | `data/raw/` 放原始資料；衍生產物一律放 `output/` | 根目錄 `AGENTS.md` §7 要求輸出目錄統一為 `output/` |
| 2026-12-10 | D-09 | corpus 分欄位 + 串接欄位 | proposal 要求欄位加權 BM25，需保留欄位邊界 |
| 2026-12-10 | D-11 | k1=1.2、b=0.75；Pyserini 驗證用同一組。**於任何實驗結果產生前固定** | 課本預設；守住「480 個 query 全部當 test、不調參」的承諾；k1/b 只做敏感度分析（T04-08） |
| 2026-12-10 | D-12 | 欄位權重 name 3、class 2、category 2、features 1、description 1。**於任何實驗結果產生前固定** | 守住不調參承諾；商品名最具辨識度、分類資訊次之、長文字欄位雜訊較多 |
| 2026-12-10 | D-13 | BM25F-a（先合併 tf 再飽和）與 BM25F-b（各欄位分數加權相加）兩種都做，報告分開寫；b_f = b。**於任何實驗結果產生前固定** | proposal 的「field-weighted BM25」有兩種常見解讀，分開比較 |
| 2026-12-10 | D-14 | 主引擎為團隊自寫；Pyserini 只用於驗證 BM25 | proposal：「Pyserini is only used to check our BM25 scores」 |
| 2026-12-10 | D-25 | 480 個 query 全部當 test、不調參；5-fold CV 只作為加分的另表 | proposal：「All 480 queries are used for testing, without parameter tuning」 |
| 2026-12-10 | D-28 | Demo 允許即時呼叫 LLM，結果寫入獨立的 `output/cache/llm_demo/`；評估一律不讀；480 個 WANDS query 優先讀正式快取 | proposal 承諾「輸入 query，三欄並排」，自由輸入的 query 沒有正式快取 |
| 2026-12-10 | D-03 | （修訂）不做可編輯安裝、不再使用 `qe_ir` 套件安裝；比照 HW3，測試檔以 `sys.path.insert(0, <src>)` 後 `from qe_ir.<模組> import`；helper 為 `src/qe_ir/testing.py`；fixture 放 `src/fixtures/` | 團隊慣例以 HW3 為範本；HW3 無 build-system、不安裝套件，測試以同一方式匯入 |
| 2026-12-10 | D-04 | （修訂）程式只放 `src/`：`src/cli.py` + 平放的 `src/qe_ir/`（約 20 個模組）；刪除 Makefile、`scripts/`、`notebooks/`、`tests/`、`configs/`；改用根目錄 `config.yaml` + `experiments.yaml`；prompt 放 `src/prompts/`，模板放 `src/templates/` | 依團隊慣例；HW1～HW3 皆無 Makefile |
| 2026-12-10 | D-02 | （補充）`src/` 每個檔案唯一負責人，兩人不修改同一個檔案；`cli.py` 歸 A，B 的子命令由 B 以 PR 新增註冊列 | 避免兩人同時修改同一檔案造成衝突 |
| 2026-12-10 | D-04 | （修訂）設定檔改用 `config.toml` + `config.local.toml.example`（`config.local.toml` 不進版控，放 API key 與本機路徑），實驗網格為 `config.toml` 的 `[[experiments]]`；fixture 移到 `term-project/fixtures/`；入口 `src/cli.py` 改名為 `src/main.py` | 比照 HW3 |
| 2026-12-11 | D-04 | （修訂）WANDS 原始資料改為手動下載至 `dataset/raw/`（同目錄另有官方 `LICENSE`、`read_dataset.ipynb`；整個 `dataset/` gitignored），取代 `data/raw/wands/`；T01-01 刪除 `data download` 子命令，改為在 DATA.md 記錄來源 URL 與 commit hash | 資料只需取得一次，手動下載較簡單；記錄 commit hash 即可重現 |
| 2026-12-11 | D-03 | （補充）測試的參考答案改用 stub：T00-03 的 stub 直接照 CONTRACTS §6 公式以迴圈計算，作為 VSM、BM25、BM25F-a、BM25F-b 的參考實作；T00-02 只提供 fixture 資料與 2～3 個極小手算案例驗證 stub；正式引擎在 fixture 上須與 stub 一致（誤差 ≤ 1e-6），BM25 另在真實資料上與 Pyserini 比對，`explain()` 加總檢查保留；B 的評估指標以 ranx 為參考答案（CONTRACTS §7） | 全部手算成本高且易錯；暴力法 stub 易讀、易審，以小案例確認公式後即可為任意 fixture 產生參考值 |
| 2026-12-11 | D-08 | WANDS 為 MIT License（`Copyright (c) 2021 ecir2022`）；使用 commit `3b74dcf`；引用 ECIR 2022 論文（[DATA.md](DATA.md)） | T01-01 探查 `dataset/LICENSE`，與 GitHub 偵測的 SPDX 一致 |
| 2026-12-11 | D-13 | （補充）BM25、BM25F-a、BM25F-b 共用 idf(t) = ln(1 + (N − df + 0.5) / (df + 0.5))（Lucene 版）；df 與 N 一律取自串接欄位 contents。**於任何實驗結果產生前固定**；T00-03 的 stub 即依此實作 | idf 恆為正；與 Pyserini／Lucene 相同，有利於 T02-06 的 D-15 比對；BM25F 的標準做法是共用文件層級的 idf，三個模型的差異只來自 tf 與長度正規化 |
| 2026-12-11 | D-13 | （補充，VSM 權重方案，原訂 T02-04 記錄）term_score(t, d) = idf(t) · (1 + log10 tf) · idf(t) / ‖d‖，idf = log10(N/df)（df 取自 contents），‖d‖ 為文件 ltc 向量長度；query 權重 w_t 由呼叫端提供（`search_text` 為原始 tf），不做 query 長度正規化 | 延續 HW2 的 ltc 文件權重，同時符合 CONTRACTS §5 的線性形式 Σ w_t · term_score；query 長度正規化不影響排序 |
| 2026-12-15 | D-30 | 修正 CONTRACTS 兩處：(1) §2 run 檔由「top-1000」改為「每個 query 最多 1000 筆（只輸出分數 > 0 的文件，可能少於 1000 筆或沒有任何列）」；(2) §5 刪除介面簽名表，只保留原則（只能透過 API 存取索引、`analyze` 唯一文字處理、線性計分、排序規則、拆解加總、同一組契約測試），簽名、回傳型別、屬性名稱與錯誤處理改以連結指向 [API.md](API.md)，不再重複；API.md「需要成員 B 確認的事項」第 3 點同步更新 | (1) 與 stub、`runs.write_run` 的既有行為一致（API.md 待確認事項 3）；(2) 同一份規格寫在兩處容易不同步，API.md 是 T00-03 的交付物且有契約測試對應 |
| 2026-12-15 | D-09 | （補充，T01-02／T01-03）(1) qid、docid 一律當**字串**處理，`query_id` 不連續，不得假設為連續整數；(2) corpus **保留原文**，大小寫、標點等正規化一律交給 `analyze()`（T02-01）；例外是 features 的篩選規則，它屬於「選哪些內容進 corpus」，在 corpus 階段處理；(3) category 以 ` / `（前後有空白）切分層級，層名本身含 `/`（如 `A/V Component Shelving`）不切開；corpus 依 CONTRACTS §2 存原始字串；(4) product_class 多值（`\|` 分隔）保留全部的值；(5) features（config 選項）：值為 `no` 的 pair 整個丟掉、值為 `yes` 的 pair 只保留 attribute 名稱、其他 pair 保留 attribute + 值；`attr:value` 與 `attr : value` 都要正確解析（以第一個 `:` 切 attribute／value，兩邊去空白）；多個冒號時 value 為第一個 `:` 之後的全部；空 attribute 的 yes pair 整個丟掉，空 attribute 或空 value 的其他 pair 原文保留；沒有 `:` 的 pair 原文保留；保留的 pair 一律用原文，以 `\|` 接回；drop／attr-only 的值清單為 `[data]` 的 config 選項；(6) `query_class` 缺值輸出空字串 | (1) 避免 `"100"`／`100` 混用與錯誤的連續編號假設（data_report §2）；(2) 單一文字處理原則（CONTRACTS §5、§9-1）；(5) 46% 的 pair 為 yes/no（data_report §4），`attr : no` 會讓 attribute 名稱成為假命中，`yes` 的資訊在 attribute 名稱本身 |
| 2026-12-15 | D-23 | 以下皆為**預設值，可在 config 修改**（`[data]`、`[eval]`）：(1) 重複標註去重 `[data] qrels_dedup`，預設 `max`（取最高 grade；另可選 `last`、`majority`）；(2) 沒有相關文件的 query（WANDS query 366）：qrels 照實輸出，T01-04 驗證器只警告、不失敗；(3) 等級映射沿用 `[eval]` 預設 Exact=2、Partial=1、Irrelevant=0 | 讓 T01-03 不被阻塞；改設定只需改 config、重跑 `data build`，不需改程式（data_report 待決事項 1、2） |
| 2026-12-15 | D-31 | T01-04 的 `data stats` 只輸出 CSV（`output/data/data_stats.csv`），不畫圖、不新增 matplotlib，統計圖於寫報告時再做；`data build` 不產生 `build_meta.json`，計數印在終端，真實資料上的數字寫進 `docs/reports/data_report.md`；`qrels_dedup` 放在 `[data]` | 避免新增依賴與 CONTRACTS 未列的產物；`[eval]` 歸成員 B，build 用的設定放 A 的區段 |
| 2026-12-15 | D-10 | `analyze()` 規則（T02-01）：(1) NFKD 去重音、彎引號轉 ASCII、轉小寫；(2) 數字後的 `''`、`"`、`inch`、`inches`、`in.`、`in`（後面接數字時除外，如 `3 in 1`）→ `inch`；(3) 數字後的 `'`（不含 `'s`）、`ft`、`ft.`、`feet`、`foot` → `foot`；(4) `NxM` 與「數字 + 固定清單單位」（如 `7qt`）拆開，其他字母數字混合（型號）不拆；(5) 小數與分數為單一 token，連字號、`/`、`\|`、`:`、引號為分隔；(6) nltk 英文停用詞，資料缺少時自動下載、失敗則報錯，不退回空清單；(7) Porter，可由 `[analyze] stemming` 關閉；(8) 規則不跨越換行；`analyzer_ver` 含規則版本號、停用詞清單與 nltk 版本 | WANDS 統計（[plans/.done.T02-ranking.md](../../plans/.done.T02-ranking.md) §0）：`''`／`"` 在數字後幾乎都是英寸、`'` 在數字後是英尺；query 寫 `decor`、商品寫 `décor`；query 有 `18x18`、`7qt` 等黏合寫法 |
| 2026-12-15 | D-15 | 門檻：WANDS 480 query 平均 top-10／top-100 重疊率 ≥ 0.90、Kendall τ（top-100 交集，τ-b）≥ 0.80、\|ΔnDCG@10\| ≤ 0.01。WANDS 同分文件多，兩邊結果先以 `api.sort_key` 重新排序再截取 top-k，τ-b 不把同分的文件對算成不一致。未達門檻時 `verify` 只標示、不當成失敗；依 AGENTS 停下調查並回報，報告寫明差異來源 | 預期差異來自 Lucene 有損的長度編碼、float32 分數與同分排序，不應被誤判為實作錯誤 |
| 2026-12-15 | D-14 | JDK 21（Pyserini ≥ 0.38／Anserini ≥ 0.36）；由成員 A 在本機安裝；Pyserini 只在本機安裝；安裝困難時改為以 subprocess 直接呼叫 Anserini jar，比對流程不變 | CI 不安裝 verify 分組，相關測試以 `skipUnless` 跳過 |
| 2026-12-15 | D-32 | numpy 放 core（索引 CSR 與向量化計分；原本已透過 pandas 間接安裝）；pyserini 放 verify（依賴達數 GB，不進 CI）；ranx 放 dev（T02-07、T04-01 替代品、B 的 T06-02 參考值） | 原型實測純 Python 跑 480 個 query 需 64 s，QE 長 query 更慢；numpy 預先計算分數可大幅縮短 |
| 2026-12-15 | D-33 | API.md 新增 `open_engine("index")`（T02-03 實作時先改 API.md 與契約測試）；預設仍為 `"stub"` | 正式引擎需要入口；只新增 kind，呼叫端不需修改；契約修改於 PR 告知 B（同 D-30） |
| 2026-12-15 | D-10 | （補充，T02-01 實作）(1) `analyze()` 只接受原始文字，不得對它的輸出再呼叫一次：Porter 不冪等（`farmhouse` → `farmhous` → `farmhou`，WANDS 約 2% 詞彙），Rocchio／RM3 直接使用索引詞，LLM 擴展只對 `raw` 分析一次（API.md）；(2) 單位詞 `feet`、`ft`、`inches` 不論前面有沒有數字都轉成 `foot`／`inch`，英寸、英尺的所有寫法最後只剩 `inch`、`foot`；(3) `d`、`m` 為 nltk 停用詞，不拆開（`5m` 保持一個 token）；`analyzer_ver` 改為 `a2-…`（規則版號 2） | query 的 `6 feet` 要對到文件的 `6 foot`；`stemming = false` 時 `inches` 也要對到 `inch`；重複分析會讓擴展詞對不上索引詞 |
| 2026-12-15 | D-10 | （已知限制）`A/V` 這類以 `/` 分開的縮寫不特別處理：`a` 是 nltk 停用詞，`A/V Component Shelving` → `v compon shelv`；不改規則版號 | 影響範圍只有少數 category 層名；為此新增特例規則不划算 |
| 2026-12-15 | D-15 | （T02-06 結果，`analyzer_ver` a2-e6fa669f1b33）WANDS 480 個 query **四項皆達到門檻**：top-10 重疊率 0.955（min 0.70）、top-100 重疊率 0.980（min 0.92）、Kendall τ-b 0.943（min 0.78）、nDCG@10 我方 0.7092 vs Pyserini 0.7086（Δ +0.0005）；fixture 四項皆為 1。**差異來源**：Lucene 以 1 byte 有損編碼文件長度（SmallFloat，長度 ≥ 24 時只保留 4 個有效位元，WANDS 87.9% 的文件長度被改變），把正式引擎的長度換成 Lucene 編碼後的值重算，top-10／top-100 重疊率與 τ 皆為 1.000，差異完全由此解釋；Lucene BM25 省略常數 (k1+1)（只改尺度）。同分比例（top-100）我方 0.119、Lucene 0.395（量化後長度相同的文件變成同分）。**比對方式的補充**：Pyserini API 回傳的分數會四捨五入到 4 位並以 1e-6 錯開同分（Anserini ScoreTiesAdjusterReranker），因此比對改用同一 Pyserini 索引上 Lucene 10.5 `BM25Similarity` 的原始分數（× (k1+1)），兩邊再以 `api.sort_key` 重新排序；Pyserini API 的名次與 Lucene 原始分數的名次在 100% 的 query 相同 | 結果寫在 `output/eval/verify/pyserini_compare.csv`；Pyserini 2.5.0、JDK 21 |
| 2026-12-15 | D-14 | Pyserini 2.5.0 安裝成功（verify 分組，含 torch 等，`.venv` 約 6.3 GB），JDK 21.0.13；不需要 Anserini jar 備案。`JAVA_HOME` 未設定時由 PATH 上的 java 推得 | 本機 `env --verify` 全部 PASS |
| 2026-12-15 | D-34 | （T02-07，`analyzer_ver` a2-e6fa669f1b33，`verify sanity`）`wands__bm25__none__base` **通過，0 個 FAIL**：run 格式正確、`analyzer_ver` 為目前版本；480 個 query 中 1 個沒有結果（383 `minnestrista`，詞不在 corpus 中）、55 個不足 1000 筆。指標（ranx；nDCG@10 分級 Exact=2／Partial=1，Recall@100、MAP 以 grade ≥ 1 為相關，judged@10 除以 10；480 個 query 平均，query 366 以 0 計入）：我方 nDCG@10 0.7092、Recall@100 0.3797、MAP 0.5740、judged@10 0.8098；Pyserini 0.7086、0.3792、0.5734、0.8088。評估流程自我檢查：oracle run 在 479 個有相關文件的 query 上 nDCG@10 皆為 1；隨機 run（seed 42）nDCG@10 0.0062、MAP 0.0004。與 Pyserini 的逐 query nDCG@10 相差 > 0.1 只有 query 424（`wayfair comforters`，+0.104）：唯一的相關文件 12352 我方第 1、Pyserini 第 2，因為 Lucene 把文件 39288 的長度由 240 編碼為 232、分數略升而超前，屬 D-15 記錄的長度編碼差異。D-15 四項皆達到。**提醒成員 B**：baseline 的 judged@10 只有 0.81，top-10 約 19% 未標註（CONTRACTS §9-4），QE 撈到的新文件被當成不相關的情況會更多 | 結果寫在 `output/eval/verify/sanity.csv`；Recall@100 偏低是因為 WANDS 每個 query 的相關文件很多（oracle 的 Recall@100 也只有 0.59），不是錯誤 |
| 2026-12-16 | D-23 | 主表維持 `{Exact=2, Partial=1, Irrelevant=0}`、`binary_threshold=1`、`qrels_dedup="max"`；另支援 `{Exact=3, Partial=1, Irrelevant=0}`（來自 $2^{\text{rel}}-1$ 指數增益）對照表，不更動主表 | 主表沿用線性分級以對齊既有 sanity 檢查；指數增益對照可檢驗高相關商品對 nDCG 排名的敏感度 |
| 2026-12-16 | D-24 | `map_depth = 1000`，對應 TREC / `ranx` `map@1000` | 與 `[output] depth = 1000` 及 T02-07 健全性檢查口徑一致 |
| 2026-12-16 | D-26 | `sig_test = "ttest"`（同時支援 `"fisher"` 置換檢定）、`alpha = 0.05`、`mtc_method = "holm"`（支援 `"none"` 關閉） | paired t-test 為標準 IR 顯著性檢定，搭配 Holm-Bonferroni 控制多方法比較之 family-wise error rate |
| 2026-12-16 | D-27 | `win_tie_epsilon = 0.01`（`\|Δ nDCG@10\| < ε` 視為平手） | 過濾微小數值波動，供 T07-01 贏/輸/平分析共用 |
| 2026-12-19 | D-06 | 僅 CPU；效率數字（T04-04）附 CPU 型號、RAM、Python 版本，不跨機器比較 | 兩位成員機器不同，延遲只在同一台機器上比較才有意義 |
| 2026-12-19 | D-16 | 5-fold CV 隨機切分，seed 取 `[output] seed`（42）；query 366（無相關文件）照常分配到 fold | 480 個 query 無天然分組；固定 seed 可重現；排除 query 366 會讓 CV 與主表的 query 集合不同 |
| 2026-12-19 | D-35 | (1) T04-01 主表 baseline 為 bm25；nDCG@10、Recall@100、MAP 各以 B 的 `significance_test()` 檢定（ttest、α = 0.05、Holm，每個指標一個 family，m = 3），judged@10 只描述；(2) condensed-list nDCG@10（B 的 `evaluate_condensed()`）只放表下對照列，結論以標準評估為準；(3) `rank_models.{md,csv}` 登記於 CONTRACTS §2；(4) `docs/reports/experiments.md`（T04-02）進版控，fixture 版只在測試暫存目錄產生；根目錄 AGENTS §7.2 只規範 `output/`，不需例外；(5) T04-08 的 k1 敏感度擴及 bm25f_a（只加 k1 一維） | (1) RQ3 需要三個指標的結論，B 的 `format_markdown_table()` 只檢定主指標；(2) 避免讀者把 condensed 當主指標；(3) T08-03 會讀這份表；(5) 驗證「k1 未針對 BM25F-a 調整」的假設（plans/T04-experiments.md §4 H3） |
| 2026-12-19 | D-36 | ranx 依分數重排、同分順序不依契約：B 的 `evaluate_run()` 與 A 的 `verify.py`（`effectiveness()`、`ndcg10()`）都直接把分數交給 ranx；`judged_at_k()` 以原始 float 排序，與 `api.sort_key`（四捨五入 6 位）不同。修法：交給 ranx 前一律先依 `api.sort_key` 排序（以名次換算的遞減分數傳入），全系統只有一套同分規則。A 的部分在 T04-01 修正（第 0 步）並重算 D-15、D-34；B 的部分由成員 A 於 PR 建議 B 採用相同作法 | WANDS 同分多（top-100 同分比例 0.119，D-15），會影響 nDCG@10、MAP；同一份 run 在不同模組評估應得到相同數字 |
| 2026-12-19 | D-15、D-34 | （D-36 修正後重算，`analyzer_ver` a2-e6fa669f1b33）`verify.py` 交給 ranx 前改依 `api.sort_key` 排序並以名次分數傳入。**D-15**：重疊率與 τ 不受影響（本來就先以 `api.sort_key` 重排）；nDCG@10 我方 0.709166 → 0.709162、Pyserini 0.708625 → 0.708539、Δ +0.00054 → +0.00062，**四項仍皆達到門檻**。**D-34**：我方 nDCG@10 0.7092（同上）、Recall@100 0.3797、MAP 0.5740、judged@10 0.8098 皆不變（四捨五入 4 位）；Pyserini nDCG@10 0.7086 → 0.7085、Recall@100 0.3792 → 0.3791、MAP 0.5734 不變；oracle、隨機 run 不變；仍 **0 個 FAIL**，query 424 仍為唯一相差 > 0.1 的 query（+0.104）。結論不變，baseline 仍可作為比較基準 | 同分只影響極少數位於截斷邊界的文件；Pyserini 受影響較多是因為其同分比例高（top-100 0.395 vs 我方 0.119）。實驗：ranx 對長串同分文件的排序不穩定（1000 篇同分時不保留輸入順序），且只差 6 位小數以下的分數依原始 float 排序，與契約不符 |
| 2026-12-19 | D-17 | Google AI Studio（Gemini API Free Tier）透過 `openai` SDK（`pyproject.toml` 選配分組 `llm`）呼叫 OpenAI-compatible 端點（`https://generativelanguage.googleapis.com/v1beta/openai/`）；`temperature = 0.0`、`max_budget_usd = 0.0`、`max_retries = 3`；API key 優先讀 `config.local.toml` `[llm] api_key_env` 指定的環境變數，未設則回退 `[llm] api_key`（不入版控）；實際 `model` id 與 `rate_limit_rpm` 於呼叫 API 前對照 AI Studio 後台填入 | 免綁卡、保持 provider-agnostic（換供應商只改 `base_url`／`model`），不影響 core／CI 依賴 |
| 2026-12-19 | D-18 | Prompt 採英文 + 結構化 JSON（`keywords`：8～12 個同義詞／子分類／材質風格詞；`pseudo_doc`：1～2 句客觀商品頁描述）+ 1-shot 跨品類自編電商例子（如 `wireless noise cancelling headphones`，非家具）；嚴禁包含任何 WANDS 480 query 或 qrels | 結構化輸出利於後續 `T05-13` 以同一份快取做組成消融；跨品類 1-shot 穩定格式且零資料洩漏 |
| 2026-12-19 | D-19 | `lambda_llm = 0.5`（`final = 0.5·orig + 0.5·expansion`），`llm_keywords_weight = 0.6`（`keywords` / `pseudo_doc` 分別 `analyze()` 一次並各自正規化後按 `0.6 / 0.4` 混合，缺一欄則用另一欄 100%） | 主表固定值，避免調參；`λ` 敏感度放 `T05-09`，組成消融放 `T05-13` |
| 2026-12-19 | D-20 | Rocchio：`fb_docs = 10`、`fb_terms = 20`、`lambda_rocchio = 0.6`、`gamma = 0.0`、`feedback_model = "bm25"`；文件向量權重採 TF-IDF（`tf · idf`，`idf` 取自 `collection_stats`）；負權重截為 0 後取 top-20 再正規化 | 標準正向 PRF 設定、主表固定值；敏感度放 `T05-11` |
| 2026-12-19 | D-21 | RM3：`fb_docs = 10`、`fb_terms = 20`、`lambda_rm3 = 0.5`、`feedback_model = "bm25"`；`P(d\|q)` 以 feedback 文件 BM25 分數線性正規化、`P(w\|d)` 採 MLE（`tf / len(d)`），加權求和得 RM1 後取 top-20 再正規化；原 query 混合交給 composer `lambda_rm3` | 課本預設且符合 CONTRACTS §3「不存最終 query」原則；敏感度放 `T05-10` |
| 2026-12-22 | D-29 | Web demo 採 Streamlit：原生元件做多欄並排（欄位清單由 `[demo] columns` 設定，預設三欄：BM25／BM25F-b〔第一欄內切換〕、Rocchio、LLM；見同日 D-29 補充）、展開看分數拆解、下拉選單；即時 LLM 失敗或逾時只影響該欄、顯示錯誤、不寫入任何快取；測試用 `streamlit.testing.v1.AppTest`（1.69.0 仍提供）；依賴放 `web` 分組並列入 `[tool.uv] default-groups`，CI 的 `uv sync --locked` 一併安裝。顯示用商品原文改由 API 新增 `engine.doc(docid)` 提供（D-37），CONTRACTS §5-1 不改 | 原生元件即可完成所需版面，程式量最少；以送出表單＋`session_state` 避免每次互動重跑查詢與重複呼叫 LLM；`AppTest` 讓 demo 可用 unittest 驗證 |
| 2026-12-22 | D-29 | （補充）Demo 版面與 T03 範圍：(1) 預設三欄，第一欄以欄內下拉選單切換 BM25／BM25F-b（預設 BM25），Rocchio、LLM 欄固定以 bm25 計分、不隨第一欄切換；`[demo] columns` 的元素可為方法清單（同欄切換，只能放排序模型）；(2) BM25F 欄用 b 變體；(3) T03-02（WANDS query 下拉選單 + 標註 + 各欄 nDCG@10）併入必做 T03-01；(4) T03-05（BM25F 欄或切換）由欄位清單涵蓋，不另做；(5) T03-06（查詢延遲顯示）暫緩。TASKS_A、OVERVIEW 加分表同步標註（#11 以刪除線保留編號） | (1) 依回饋由四欄改為三欄；送出時所有方法都計算，欄內切換只換顯示，跨欄名次與 nDCG 依目前顯示的欄；(2) 主表 nDCG@10 b 0.7569 高於 a 0.7389，改 a 只需改 `columns`；(3) 標註與 nDCG 是 demo 說明 QE 效果的主要依據，nDCG 用 B 的評估工具，數字與報告一致；(4) 必做欄已含 BM25F，切換功能沒有額外價值；(5) 簡報時間有限（10 分鐘），延遲顯示的展示價值低；查詢效能已由 T04-04 的效率量測呈現（細節見 plans/T03-demo.md §1、§8） |
| 2026-12-22 | D-37 | API.md 新增 `engine.doc(docid)`（T03 第 1 步先改 API.md 與契約測試 `EngineContract`）：回傳原始欄位、僅供顯示；stub 直接回傳建構時讀入的 corpus；正式引擎延遲載入索引 meta 記錄的 corpus（比對 sha256 與 docid 集合，不符 → `RuntimeError`），不改索引格式、不需重建 | demo 需要顯示商品原文，而系統原則規定只能透過 API 存取資料；同一個介面也可供案例分析使用 |
| 2026-12-23 | D-38 | 加分項範圍調整：(1) **放棄** T04-06（5-fold CV）、T04-07（stemming 消融）、T03-06（查詢延遲顯示；取代 2026-12-22 D-29 補充的「暫緩」）、T04 計畫的檢查 7（未標註文件人工抽查）與第 2 階段的完整 RQ3 分析（`rank-report rq3`）；RQ3 改為之後在報告中以精簡方式處理（逐 query 比較加少數 `explain()` 案例），不另開工項；(2) T04-08 縮小為只做 bm25f_a 的 k1 一維掃描（b 與欄位權重固定，標「敏感度分析」、不改主表），維持加分項。OVERVIEW 加分表保留編號、以刪除線標示放棄 | 簡報只有 10 分鐘、期末報告時間有限，這些項目工作量大或對結論的貢獻低；T04-08 的 k1 掃描用來檢驗 BM25F-a 不如 BM25F-b 是否因為 k1 未針對它調整 |
