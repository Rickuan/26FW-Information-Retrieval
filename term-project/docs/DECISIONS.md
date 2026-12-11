# 決策

> 公式與參數的完整定義只寫在 [CONTRACTS](CONTRACTS.md)；本檔只記錄值、理由與狀態。
> 狀態：✅ 已定案；⏳ 待定（附預設建議）；⚠️ 需另一方配合或待特定成員定值。

## 決策表

| ID | 問題 | 決策或預設建議 | 決策者 | 狀態 | 阻塞的 task |
|---|---|---|---|---|---|
| D-01 | 專案範圍 | 必做全部完成；加分依 [OVERVIEW](OVERVIEW.md) 的優先順序挑選 | 共同 | ✅ | 全部 |
| D-02 | 分工與 review 流程 | 依三個 TASKS 檔與 [CONTRACTS §8](CONTRACTS.md#8-ab-交接表與接合點)；`src/` 每個檔案唯一負責人（[CONTRACTS §1](CONTRACTS.md#1-目錄結構)）；PR 由另一位成員 review | 共同 | ✅ | 全部 |
| D-03 | 測試框架、位置、命名與匯入方式 | 見 [CONTRACTS §1.2](CONTRACTS.md#12-測試規則) | 共同 | ✅ | 全部 |
| D-04 | 目錄結構、設定檔、入口與輸出目錄 | 以 HW3 為範本：程式只放 `src/`（入口 `src/main.py` + 平放的 `src/qe_ir/`）；無 Makefile、`scripts/`、`notebooks/`、`tests/`；`config.toml`（含實驗網格 `[[experiments]]`）+ 不進版控的 `config.local.toml`（範例檔 `config.local.toml.example`）；fixture 放 `fixtures/`；原始資料放 `dataset/raw/`（手動下載），衍生產物放 `output/`（[CONTRACTS §1](CONTRACTS.md#1-目錄結構)） | 共同 | ✅ | T00-01 |
| D-05 | 交接產物（`output/expansions/`、`output/cache/llm/`）的版控與交接方式 | 建議兩目錄進版控（估計必做約 4–5 MB），其餘 `output/` 仍 ignore；備案為 GitHub Release 附件。與根目錄 `AGENTS.md` §7.2 衝突，需確認例外。`output/cache/llm_demo/` 一律不進版控（[CONTRACTS §1.1](CONTRACTS.md#11-交接產物的版控)） | 共同 | ⚠️ 待共同確認 | T00-01、T03-01、T08-02 |
| D-06 | 運算資源（RAM、磁碟）、Python 版本 | 假設僅 CPU；Python 依 repo 設定 | 共同 | ⏳ | T04-04 |
| D-07 | 報告語言、格式與交付規範 | 依課程規定 | 共同 | ⏳ | T08-01、T08-04 |
| D-08 | 資料授權與引用（WANDS） | MIT License；來源 commit、引用格式記錄於 [DATA.md](DATA.md) | A | ✅ | T01-01 |
| D-09 | 文件欄位組成 | 分欄位 name、class、category（保留 `/` 分層）、description、features，外加串接欄位 `contents`（依 T01-01 確認欄位存在） | A | ✅ | T01-02 |
| D-10 | `analyze()` 細節（tokenizer、stemmer、停用詞、大小寫、`/` 與 `:` 的處理） | 延續 HW1/HW2 的作法為起點 | A | ⏳ | T02-01 |
| D-11 | BM25 的 k1、b | k1=1.2、b=0.75（[CONTRACTS §6](CONTRACTS.md#6-排序模型定義)） | 共同 | ✅ | T00-02、T02-03、T02-06 |
| D-12 | 欄位權重 | name 3、class 2、category 2、features 1、description 1（[CONTRACTS §6](CONTRACTS.md#6-排序模型定義)） | 共同 | ✅ | T00-02、T02-04 |
| D-13 | BM25F 兩種變體的定義；idf；VSM 權重方案 | 依 [CONTRACTS §6](CONTRACTS.md#6-排序模型定義)，b_f = b；BM25 類 idf = ln(1 + (N − df + 0.5)/(df + 0.5))，df 與 N 取自 contents；VSM 為文件端 ltc、query 端乘 idf（見決策紀錄 2026-12-11） | A | ✅ | T00-03、T02-03、T02-04 |
| D-14 | Pyserini／Java 的用途與安裝 | 只用於 BM25 驗證與選配的 RM3 交叉驗證；可否安裝由 T00-01 的環境檢查確認 | A | ✅（用途）／⏳（安裝） | T02-06 |
| D-15 | Pyserini 比對的門檻 | 指標見 [CONTRACTS §9](CONTRACTS.md#9-技術注意事項)；門檻由 A 於 T02-06 前定案 | A | ⏳ | T02-06、T02-07 |
| D-16 | 5-fold CV 的 fold 切分方式與 seed | 隨機切分、固定 seed | A | ⏳ | T04-06 |
| D-17 | LLM 供應商、模型、API key 提供方式、預算上限、temperature | 小型快速模型、低溫度；上限由 B 決定 | B | ⏳ | T05-01、T05-02 |
| D-18 | Prompt 語言與輸出格式；few-shot 來源 | 英文；不得使用任何 test query（即全部 480 個 query） | B | ⏳ | T05-02 |
| D-19 | λ_llm 預設值 | — | B | ⚠️ 待 B 定值 | T05-04、T05-07、T05-09 |
| D-20 | Rocchio 參數（回饋文件數、擴展詞數、λ_rocchio 等） | — | B | ⚠️ 待 B 定值 | T05-05 |
| D-21 | RM3 參數（fb_docs、fb_terms、λ_rm3） | — | B | ⚠️ 待 B 定值 | T05-06 |
| D-22 | QE 是否疊在 BM25F 上 | 由 A、B 共同決定是否做；若做，由 B 執行 | 共同 | ⚠️ 待共同確認 | T05-12 |
| D-23 | 分級映射與二元門檻 | 預設見 [CONTRACTS §10](CONTRACTS.md#10-評估協議) | B | ⚠️ 待 B 確認 | T06-01、T01-03、T06-02 |
| D-24 | 指標集合與 MAP 截斷深度 | nDCG@10、Recall@100、MAP、judged@10；MAP 深度預設同 run 深度（1000） | B | ⏳ | T06-02 |
| D-25 | 切分策略 | 見 [CONTRACTS §10](CONTRACTS.md#10-評估協議) | 共同 | ✅ | T06、T04-06 |
| D-26 | 顯著性檢定方法、α、多重比較校正 | paired test、α=0.05、做校正 | B | ⏳ | T06-03 |
| D-27 | 贏/輸/平門檻 ε | 0.01 | B | ⏳ | T07-01 |
| D-28 | Demo 是否即時呼叫 LLM | 允許，僅限 demo（[CONTRACTS §9](CONTRACTS.md#9-技術注意事項) 第 7 點） | A（需 B 配合 T05-08） | ✅ | T03-01、T05-08 |
| D-29 | Web demo 框架 | —（若框架需要模板，放 `src/templates/`） | A | ⏳ | T03-01 |

## 決策紀錄

> 之後的決策由 agent 依此格式追加於表尾。

| 日期 | ID | 決策 | 決策者 | 理由 |
|---|---|---|---|---|
| 2026-12-10 | D-01 | 必做 = proposal 承諾內容；其餘為依序排列的加分項 | 共同 | 對齊已繳交的 proposal |
| 2026-12-10 | D-02 | 成員 A：資料解析、索引與 BM25F 排序、網頁介面；成員 B：查詢擴展、評估資料集建立、分析；PR 由另一位成員 review | 共同 | 團隊分工協議 |
| 2026-12-10 | D-03 | unittest + `[filename].test.py` 鄰近被測模組，逐檔 `uv run python` 執行；不用 pytest、不用 conftest；helper 放 `qe_ir.testing`；`qe_ir` 可編輯安裝、不改 `sys.path`；fixture 放 `tests/fixtures/`；`term-project/` 有自己的 `pyproject.toml` 與 `uv.lock` | 共同 | 依根目錄 `AGENTS.md` 並沿用 HW1～HW3 與 repo CI 的執行方式 |
| 2026-12-10 | D-04 | `data/raw/` 放原始資料；衍生產物一律放 `output/` | 共同 | 根目錄 `AGENTS.md` §7 要求輸出目錄統一為 `output/` |
| 2026-12-10 | D-09 | corpus 分欄位 + 串接欄位 | A | proposal 要求欄位加權 BM25，需保留欄位邊界 |
| 2026-12-10 | D-11 | k1=1.2、b=0.75；Pyserini 驗證用同一組。**於任何實驗結果產生前固定** | 共同 | 課本預設；守住「480 個 query 全部當 test、不調參」的承諾；k1/b 只做敏感度分析（T04-08） |
| 2026-12-10 | D-12 | 欄位權重 name 3、class 2、category 2、features 1、description 1。**於任何實驗結果產生前固定** | 共同 | 守住不調參承諾；商品名最具辨識度、分類資訊次之、長文字欄位雜訊較多 |
| 2026-12-10 | D-13 | BM25F-a（先合併 tf 再飽和）與 BM25F-b（各欄位分數加權相加）兩種都做，報告分開寫；b_f = b。**於任何實驗結果產生前固定** | A | proposal 的「field-weighted BM25」有兩種常見解讀，分開比較 |
| 2026-12-10 | D-14 | 主引擎為團隊自寫；Pyserini 只用於驗證 BM25 | A | proposal：「Pyserini is only used to check our BM25 scores」 |
| 2026-12-10 | D-25 | 480 個 query 全部當 test、不調參；5-fold CV 只作為加分的另表 | 共同 | proposal：「All 480 queries are used for testing, without parameter tuning」 |
| 2026-12-10 | D-28 | Demo 允許即時呼叫 LLM，結果寫入獨立的 `output/cache/llm_demo/`；評估一律不讀；480 個 WANDS query 優先讀正式快取 | A | proposal 承諾「輸入 query，三欄並排」，自由輸入的 query 沒有正式快取 |
| 2026-12-10 | D-03 | （修訂）不做可編輯安裝、不再使用 `qe_ir` 套件安裝；比照 HW3，測試檔以 `sys.path.insert(0, <src>)` 後 `from qe_ir.<模組> import`；helper 為 `src/qe_ir/testing.py`；fixture 放 `src/fixtures/` | 共同 | 團隊慣例以 HW3 為範本；HW3 無 build-system、不安裝套件，測試以同一方式匯入 |
| 2026-12-10 | D-04 | （修訂）程式只放 `src/`：`src/cli.py` + 平放的 `src/qe_ir/`（約 20 個模組）；刪除 Makefile、`scripts/`、`notebooks/`、`tests/`、`configs/`；改用根目錄 `config.yaml` + `experiments.yaml`；prompt 放 `src/prompts/`，模板放 `src/templates/` | 共同 | 依團隊慣例；HW1～HW3 皆無 Makefile |
| 2026-12-10 | D-02 | （補充）`src/` 每個檔案唯一負責人，兩人不修改同一個檔案；`cli.py` 歸 A，B 的子命令由 B 以 PR 新增註冊列 | 共同 | 避免兩人同時修改同一檔案造成衝突 |
| 2026-12-10 | D-04 | （修訂）設定檔改用 `config.toml` + `config.local.toml.example`（`config.local.toml` 不進版控，放 API key 與本機路徑），實驗網格為 `config.toml` 的 `[[experiments]]`；fixture 移到 `term-project/fixtures/`；入口 `src/cli.py` 改名為 `src/main.py` | 共同 | 比照 HW3 |
| 2026-12-11 | D-04 | （修訂）WANDS 原始資料改為手動下載至 `dataset/raw/`（同目錄另有官方 `LICENSE`、`read_dataset.ipynb`；整個 `dataset/` gitignored），取代 `data/raw/wands/`；T01-01 刪除 `data download` 子命令，改為在 DATA.md 記錄來源 URL 與 commit hash | A | 資料只需取得一次，手動下載較簡單；記錄 commit hash 即可重現 |
| 2026-12-11 | D-03 | （補充）測試的參考答案改用 stub：T00-03 的 stub 直接照 CONTRACTS §6 公式以迴圈計算，作為 VSM、BM25、BM25F-a、BM25F-b 的參考實作；T00-02 只提供 fixture 資料與 2～3 個極小手算案例驗證 stub；正式引擎在 fixture 上須與 stub 一致（誤差 ≤ 1e-6），BM25 另在真實資料上與 Pyserini 比對，`explain()` 加總檢查保留；B 的評估指標以 ranx 為參考答案（CONTRACTS §7） | A（TASKS_B 的改動待 B 確認） | 全部手算成本高且易錯；暴力法 stub 易讀、易審，以小案例確認公式後即可為任意 fixture 產生參考值 |
| 2026-12-11 | D-08 | WANDS 為 MIT License（`Copyright (c) 2021 ecir2022`）；使用 commit `3b74dcf`；引用 ECIR 2022 論文（[DATA.md](DATA.md)） | A | T01-01 探查 `dataset/LICENSE`，與 GitHub 偵測的 SPDX 一致 |
| 2026-12-11 | D-13 | （補充）BM25、BM25F-a、BM25F-b 共用 idf(t) = ln(1 + (N − df + 0.5) / (df + 0.5))（Lucene 版）；df 與 N 一律取自串接欄位 contents。**於任何實驗結果產生前固定**；T00-03 的 stub 即依此實作 | A | idf 恆為正；與 Pyserini／Lucene 相同，有利於 T02-06 的 D-15 比對；BM25F 的標準做法是共用文件層級的 idf，三個模型的差異只來自 tf 與長度正規化 |
| 2026-12-11 | D-13 | （補充，VSM 權重方案，原訂 T02-04 記錄）term_score(t, d) = idf(t) · (1 + log10 tf) · idf(t) / ‖d‖，idf = log10(N/df)（df 取自 contents），‖d‖ 為文件 ltc 向量長度；query 權重 w_t 由呼叫端提供（`search_text` 為原始 tf），不做 query 長度正規化 | A | 延續 HW2 的 ltc 文件權重，同時符合 CONTRACTS §5 的線性形式 Σ w_t · term_score；query 長度正規化不影響排序 |
