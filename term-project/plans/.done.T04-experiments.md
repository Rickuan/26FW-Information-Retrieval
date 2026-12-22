# T04 排序實驗（成員 A）

> 任務與 DoD 見 [TASKS_A](../docs/specs/TASKS_A.md)（T04-01～T04-08）；模型與固定參數見 [CONTRACTS §6](../docs/specs/CONTRACTS.md#6-排序模型定義)；評估協議見 [CONTRACTS §10](../docs/specs/CONTRACTS.md#10-評估協議)；評估設定見 `config.toml` 的 `[eval]`（D-23、D-24、D-26、D-27）。
> 程式：`src/qe_ir/rank_experiments.py`（`rank-report` 子命令）、`src/qe_ir/runs.py`（登錄表、網格）、`src/qe_ir/verify.py`（第 0 步）及其 `*.test.py`。一個 task 一個分支、一個 PR（`feat/term-project-T04-01-models`、`feat/term-project-T04-02-registry`…）。

## Task Tracking（⏳ 待辦／🚧 進行中／✅ 完成）

| 階段 | 項目 | 依賴 B | 狀態 | Commit 規劃 / hash |
|---|---|---|---|---|
| 0 | 定案 §7 待決事項；D-06、D-16、D-35、D-36 記入 DECISIONS；表格登記 CONTRACTS §2（PR 中告知 B） | 共同（契約） | 🚧 文件已改，待 commit | `📝 doc(decisions)`、`📝 doc(contracts)` |
| 0 | T04-01 前置：`verify.py` fixture 同分案例測試（修正前失敗） | — | ✅ 未 commit | `🧪 test(verify): tie-order cases` |
| 0 | T04-01 前置：`verify.py` 交給 ranx 前依 `api.sort_key` 排序（§3） | — | ✅ 未 commit | `🐛 fix(verify): sort ties by api.sort_key` |
| 0 | T04-01 前置：重跑 `verify pyserini`／`sanity`，D-15、D-34 新值寫入 DECISIONS | — | ✅ 未 commit | `📝 doc(decisions): recompute D-15 D-34` |
| 1 | T04-01 `rank-report models`：四個 model 主表 + 顯著性 + judged@10（fixture 測試） | `evaluate.py` ✅ 已有 | ✅ 未 commit | `✨ feat(rank-report): model comparison table`、`🔧 chore(config): experiments grid` |
| 1 | T04-01 WANDS 產表（**暫定版**，標註同分問題未修）| — | ✅ 2026-12-19 | 無 commit（產物不進版控） |
| 1 | T04-02 `rank-report registry` → `docs/reports/experiments.md`（fixture 測試） | `eval --fixture` ✅ | ✅ 未 commit | `🔧 chore(config): experiments_report path`、`✨ feat(runs): experiment registry`、`📝 doc(reports): experiments registry` |
| 2 | RQ3 分析：BM25F-a vs BM25F-b（§4，含未標註文件抽樣） | T07-01 可選 | ⏳ | `✨ feat(rank-report): rq3 field analysis` |
| 3 | B 修正同分排序後重跑（§3）；表格與登錄表轉正式 | **B 修正**（D-36） | ⏳ | `📝 doc(reports): regenerate experiments` |
| 加分 | T04-03 網格 `run --grid`（§5） | QE 項目待 T05-04 | ✅ 未 commit | `♻️ refactor(runs): produce_run`、`✨ feat(runs): experiment grid` |
| 加分 | T04-05 欄位消融（§5）；WANDS 表已產生（暫定） | — | ✅ 未 commit | `♻️ refactor(runs): search_queries`、`🔧 chore(config): ablation grid`、`✨ feat(rank-report): field ablation` |
| 加分 | T04-04 效率（§5）；WANDS 已量測 | — | ✅ 未 commit | `✨ feat(rank-report): efficiency` |
| 暫緩 | 檢查 7、T04-06、T04-07、T04-08（2026-12-19 縮小範圍） | — | 暫緩 | — |
| 收尾 | 歸檔 `.done.T04-experiments.md` | — | ⏳ | `🚚 doc(plan)` |

## 1. T04-01 排序模型比較主表

- **輸入**：既有 4 個 run（`wands__{vsm,bm25}__none__base`、`wands__bm25f_{a,b}__none__w32211`，產生方式見 [README](../README.md)）+ qrels。
- **計算一律呼叫 B 的公開函式**：`evaluate.evaluate_runs()` 取平均與逐 query 指標，`evaluate.significance_test()` 做檢定；`sig_test`、`alpha`、`mtc_method`、`binary_threshold`、`map_depth` 全由 `evaluate.eval_settings()` 讀 `[eval]`。A 不另寫指標或檢定。
- **不覆寫 B 的產物**：在記憶體中計算，不寫 `metrics.csv`／`per_query.csv`／`summary.md`（`eval --runs` 只給子集時會覆寫整份 `metrics.csv`）。
- **baseline = `wands__bm25__none__base`**；比較對象 vsm、bm25f_a、bm25f_b（每個指標一個 family，m = 3，Holm 校正）。
- **欄位**：model｜nDCG@10｜Δ｜adj p｜Recall@100｜Δ｜adj p｜MAP｜Δ｜adj p｜judged@10｜Δ judged@10。顯著者加 `*`（adj p < α）。表下方自動附註：檢定方法、α、校正、n = 480（query 366 以 0 計入）、`analyzer_ver`、各 run 的 git commit。
- B 的 `format_markdown_table()` 只檢定主指標，因此 A 對三個指標各呼叫一次 `significance_test()`；judged@10 只描述、不檢定（D-35）。
- **judged@10 與未標註文件**：bm25 的 judged@10 為 0.81（D-34），top-10 約 19% 未標註且被當成不相關（CONTRACTS §9-4）。表下附註只陳述事實：未標註文件視為不相關、各 model 的 judged@10 不同；condensed-list 的 nDCG@10（B 的 `evaluate_condensed()`，已實作）只放表下對照列，並註明它本身偏向未標註文件較多的系統，結論以標準評估為準（D-35）。不在表中寫歸因結論。
- **輸出**：`output/eval/tables/rank_models.md`（報告用）與 `rank_models.csv`（長格式 `run_name,metric,value,delta,raw_p,adj_p,is_sig`，供 T08-03 合成總表）。檔名與 CSV 格式以 [CONTRACTS §2](../docs/specs/CONTRACTS.md#2-資料契約)「排序模型比較表」為準。
- **重生**：`uv run python src/main.py rank-report models [--fixture]`；run 清單由 `[[experiments]]` 中 `qe = "none"` 的項目決定（或 `--runs`）。
- **測試**：fixture 上 4 個 run（stub 產生）跑通；檢查 Δ、adj p 與直接呼叫 `significance_test()` 一致、CSV 欄位、baseline 不在檢定列。

- **與計畫的落差**：(1) 第 0 步建議先 commit 修正、再 commit 測試（AGENTS 禁止 commit 失敗的測試）；git 由使用者處理；(2) 另以一個 `🔧 chore(config)` commit 在 `[[experiments]]` 加入 vsm、bm25f_a、bm25f_b，讓預設 run 清單包含四個 model；(3) 「暫定」標註由 `b_ties_follow_contract()` 自動判斷：程式用一個同分案例測試 B 的 `evaluate_run()`，B 修正後重跑即自動移除標註，不需改程式。

## 2. T04-02 實驗登錄表

- **來源**：`output/runs/*.meta.json`（[CONTRACTS §2](../docs/specs/CONTRACTS.md#2-資料契約) 的 run meta）+ B 產出的 `output/eval/metrics.csv`（只讀）。
- **每列一個 run**：run_name｜model｜qe｜variant｜created_at｜git commit（dirty 標 `+`）｜`analyzer_ver`｜關鍵參數（k1、b、欄位權重、λ；取自 meta `extra`／`config`）｜nDCG@10｜Recall@100｜MAP｜judged@10。
- **警示欄**：缺 meta、`analyzer_ver` 與目前 `analyze()` 不符（失效）、git dirty、run 比 `metrics.csv` 新（指標過期）、`metrics.csv` 無此 run。
- **輸出**：`docs/reports/experiments.md`（進版控，D-35；含「由指令產生，勿手改」標頭；**不含產生時間**，輸入沒變時重新產生不會有 diff）。指令：`uv run python src/main.py rank-report registry [--fixture]`。
- **測試**：暫存目錄中以 `eval --fixture --out-dir <tmp>` 產生真的 fixture `metrics.csv`（不需假檔、不動 `fixtures/`），再產生登錄表並檢查列數、欄位與警示。
- **與計畫的落差**：(1) 輸出路徑不寫死，新增 `[paths] experiments_report`（並登記於 `config.py` 的 `SCHEMA`）；(2) `--fixture` 必須搭配 `--out`，避免覆寫正式登錄表；(3) 登錄表函式放 `runs.py`（CONTRACTS §1 的負責檔案），子命令放 `rank_experiments.py`；(4) 單元測試另用假 `metrics.csv` 涵蓋各種警示，端對端測試用 B 的 `eval --fixture`；(5) k1、b 只對 bm25 類列出（vsm 不使用）。

## 3. 已知問題：B 的 `evaluate_run` 沒有先依契約排序同分文件

- **現況**：`evaluate_run()` 把 `{docid: score}` 直接交給 ranx，ranx 依分數重排，**同分文件的順序不保證是契約的「分數四捨五入 6 位後降冪、docid 字串升冪」**（[CONTRACTS §5](../docs/specs/CONTRACTS.md#5-加權-query-介面)、`api.sort_key`）。WANDS 同分多（top-100 同分比例 0.119，D-15），會影響 nDCG@10、MAP；Recall@100 只在同分跨越第 100 名時受影響。`judged_at_k()` 有自行排序，但用原始 float 而非四捨五入 6 位，也與 `api.sort_key` 略有出入。
- **處理**（D-36）：A 不改 `evaluate.py`（負責人為 B）。於 PR 建議 B 的 `evaluate_run()`、`judged_at_k()` 也使用 `api.sort_key`（排序後以名次換算的遞減分數交給 ranx），全系統只有一套同分規則；附 fixture 同分案例當測試。修正前 T04-01 照常產表，檔頭標「暫定：同分排序未依契約」，A 端不寫轉接層繞過。
- **B 修正後須重跑**：(1) `eval`（全部 run）→ `metrics.csv`、`per_query.csv`；(2) `rank-report models`（T04-01 表 + condensed 列）；(3) `rank-report registry`（T04-02）；(4) §4 的 RQ3 分析；(5) 已產生的加分結果（T04-05～T04-08）；(6) 報告與 T08-03 總表中引用的數字。B 自己的 QE 結果與 T03-02 demo 的 nDCG@10 會連帶改變，由 B 確認。
- **A 端修正（T04-01 第 0 步）**：A 自己的 `verify.py`（`effectiveness()`、`ndcg10()`）也直接把分數交給 ranx。修法：以 `api.sort_key` 排序後，以名次換算的遞減分數（如 `n − rank`）交給 ranx，兩個函式共用同一個小函式；指標、grade 映射、門檻皆不變。驗收：fixture 同分案例（同分文件分屬相關／不相關）修正前失敗、修正後通過，既有測試不放寬；WANDS 重算 D-15 四項門檻與 D-34 指標，附修正前後差異寫入 DECISIONS；若 D-15 未達門檻，依 term-project AGENTS 停下回報。

## 4. RQ3 素材：BM25F-a 為何低於 BM25F-b

**可能原因（假設）**

| # | 假設 | 說明 |
|---|---|---|
| H0 | 評估誤差 | 同分排序（§3）或未標註文件（兩者 judged@10 不同）造成部分差距，並非模型本身 |
| H1 | 欄位權重被飽和壓縮 | BM25F-a 在飽和前加權 tf，`w_f` 放大 tf̃ 後很快接近飽和，name=3 與 description=1 的實際差距被壓小；BM25F-b 在飽和後加權，權重以線性方式保留 |
| H2 | 多欄位命中的獎勵不同 | 商品類型詞常同時出現在 name、class、category；BM25F-b 對每個欄位各給一份飽和分數再相加，BM25F-a 合併後只飽和一次。若 WANDS 的相關性與「詞落在多個結構化欄位」相關，b 較有利 |
| H3 | k1 未針對 BM25F-a 調整 | k1 = 1.2 是串接 BM25 的預設（D-11）；tf̃ 的尺度被權重放大（Σw = 9），相同 k1 對 a 來說等同更早飽和，文獻中 BM25F 通常另調 k1 |
| H4 | 短欄位的長度正規化 | b_f = b = 0.75 套在 class、category 這類極短欄位，長度比 len_f/avglen_f 變異大；兩種模型受影響的位置不同（a 在合併前、b 在各欄位內） |

idf 兩者相同（皆取自 contents，D-13），可排除。

**T04-01 暫定結果的兩種解釋（目前無法區分）**：標準評估 b > a（nDCG@10 0.7569 vs 0.7389），condensed-list 翻轉為 a > b（0.8482 vs 0.8248）；judged@10 b 0.8902、a 0.8423。

- **(E1) 標註池偏差**：a 的 top-10 未標註文件較多，其中有相關文件被當成不相關，標準評估低估 a。
- **(E2) condensed-list 本身的偏差**：condensed-list 移除未標註文件後，其後的已標註文件往前遞補；未標註文件越多的系統遞補越多，condensed 分數因此偏向 a，翻轉可能只是這個偏差造成的。
- 兩者對 a 的未標註文件的預測不同：E1 預期其中相當比例相關，E2 不需要它們相關。檢查項目 7 以人工判斷區分；在此之前報告只陳述兩種解釋，不下結論。

**驗證分析**（數字只用既有 run 與 B 的逐 query 指標；不調參，掃描一律稱敏感度分析）

1. **逐 query 比較（H0～H4 的總覽）**：a vs b 的 ΔnDCG@10 分布、贏/輸/平（ε = 0.01，D-27；B 的 T07-01 可用時改用它）、a 直接對 b 的配對檢定（B 的 `significance_test`，baseline 設為 bm25f_b；此比較不在主表 family 內，另列並註明）。
2. **H0**：兩者逐 query 的 judged@10 差與 ΔnDCG@10 的關係；condensed-list 下差距的變化（只作描述，見上方 E1／E2）；§3 修正前後差距是否改變。
3. **H1、H3**：用 `explain()` 取 a 的 top-10 文件中各詞的 tf̃ 與飽和比 tf̃/(k1+tf̃)，統計接近 1（> 0.9）的比例；對照 b 各欄位的飽和比。
4. **H2**：用 `explain()` 統計兩者 top-10 文件中每個 query 詞命中的欄位數，以及各欄位貢獻占比；依「命中欄位數」分組比較 ΔnDCG@10。
5. **案例**：a 輸最多與贏最多的各 3 個 query，用 `explain()` 列出兩者 top-1／top-3 的分數拆解與 grade，人工寫成報告案例。
6. **加分項的佐證**：T04-05 欄位消融（a、b 各移除一個欄位，看哪個欄位造成兩者差距）；T04-08 對 bm25f_a 做 k1 敏感度（驗證 H3，D-35；T04-08 暫緩）。
7. **（暫緩）未標註文件抽樣（區分 E1／E2，盲判）**：分別從 bm25f_a 與 bm25f_b 每個 query 的 top-10 中、不在 qrels 的 (query, 文件) 配對裡，以固定 seed（`[output] seed`）各均勻抽 25 篇（同分順序依 `api.sort_key`）；兩組合併後以同一 seed 打亂順序，同一配對被兩組抽中時只列一次。清單 `output/eval/tables/rq3_unjudged_sample.csv`（與同內容的 `.md`）**不顯示來源 model**，欄位：`sample_id, qid, query, rank, docid, name, class, category, judgment`（`rank` 為該 model 中的名次，兩組皆有時取較前者）；`judgment` 留空，由人依 WANDS 的 Exact／Partial／Irrelevant 填寫。來源另存 `rq3_unjudged_sample_key.csv`（`sample_id, model, rank`，一個配對可有兩列），判斷完成後再合併統計兩組的相關比例。商品欄位取自 corpus。人工判斷只用來解讀 RQ3，不回寫 qrels、不進任何主表。

**輸出**：`rank-report rq3` → `output/eval/tables/rq3_*.csv` + 案例 markdown（含項目 7 的抽樣清單）；結論寫入報告 RQ3 章節。

## 5. 加分（依 TASKS_A 順序）

| ID | 內容 | 安排 | 重點 |
|---|---|---|---|
| T04-03 | 網格執行器 `run --grid` | **先做** | `[[experiments]]` 每項可覆寫 model、欄位權重、k1、b、`analyze.stemming`；run 已存在且 meta 的 `analyzer_ver`、參數一致則跳過，`--force` 重跑；`qe ≠ none` 的項目在 B 的 runner（T05-04）提供前略過並提示 |
| T04-04 | 效率 | **先做**（成本低） | `efficiency.csv`（`item,value,unit`）：索引大小、建索引時間、四個 model 的 query 延遲 p50/p95（480 query，暖機後計時）；硬體資訊（CPU 型號、RAM、Python 版本）依 D-06 寫在報告，不跨機器比較 |
| T04-05 | 欄位消融 | **先做**（RQ3 直接需要） | a、b 各 5 個 run，`w_f = 0`，variant 如 `w02211`；idf 仍取自 contents（不變），表格同 T04-01 格式（baseline 為未消融的同模型） |
| T04-06 | 5-fold CV | **暫緩** | fold 依 D-16（隨機、seed 42、含 query 366）；先對權重網格算一次全部 480 query 的逐 query nDCG@10，再在訓練 fold 選參數，保留 fold 取分數；另表呈現。需先估網格大小與耗時再跑 |
| T04-07 | Stemming 消融 | **暫緩** | `stemming = false` 另建索引（新 `analyzer_ver`），variant `nostem`；四個 model 各一 run |
| T04-08 | k1/b 敏感度 | **暫緩** | bm25 的 k1 × b 小網格 + bm25f_a 的 k1 一維（D-35），標「敏感度分析」，不改主表 |

- **T04-03 落差**：(1) 單一 run 與網格共用 `produce_run()`；query 以該實驗的 analyzer 斷詞（等同 `search_text`，stemming 覆寫時才不同），WANDS 上與既有 run 逐位元組相同；(2) 跳過條件另加 queries 與索引 meta 的 sha256；`--only`、`--dry-run` 為額外選項；(3) `rank.test.py` 中「`--grid` 尚未實作 → 回傳 2」的斷言改為「不合法的 `--only` → 回傳 2」（規格變更，非放寬）。

- **T04-05 落差**：輸出 `output/eval/tables/rank_ablation.{md,csv}`（格式同 `rank_models.csv`，尚未登記於 CONTRACTS §2）；每個 model × 指標一個 Holm family（m = 5）；消融清單由 `ablation_experiments()` 定義，測試確保 config 的 `[[experiments]]` 與它一致。

- **T04-04 落差**：`efficiency.csv` 只放數值（含延遲 mean、暖機時間、存檔／載入時間、RSS 峰值、核心數、RAM）；CPU 型號、Python、OS 等文字規格寫在 `tables/efficiency.md`；索引在記憶體重建並存到暫存目錄，不動正式索引；`--fixture` 須搭配 `--out-dir`。

## 6. 不做／界線

- 不改 `evaluate.py`、B 的產物與 `[eval]`；不在主表使用 CONTRACTS §6 以外的參數；`fixtures/`、`config.toml` 的變更在實作階段才做（`[[experiments]]` 新增 4 個 model 項目）。

## 7. 已定案事項（2026-12-19，記入 DECISIONS）

| # | 事項 | 決定 | 記錄 |
|---|---|---|---|
| 1 | 表格產物登記進 CONTRACTS | 登記 `rank_models.{md,csv}` 的路徑與 CSV 欄位；PR 中告知 B | CONTRACTS §2、D-35 |
| 2 | 主表檢定的指標 | nDCG@10、Recall@100、MAP 各一個 Holm family（m = 3）；judged@10 不檢定 | D-35 |
| 3 | condensed-list 的位置 | 表下對照列 | D-35 |
| 4 | 同分修正前是否產表 | 先產暫定版並標註，不寫轉接層 | D-36 |
| 5 | T04-08 擴及 bm25f_a 的 k1 | 擴及（只加 k1 一維） | D-35 |
| 6 | D-06 運算資源 | 僅 CPU；附 CPU 型號、RAM、Python 版本，不跨機器比較 | D-06 |
| 7 | D-16 fold 切分 | 隨機、seed 42、query 366 照常分配 | D-16 |
| 8 | `docs/reports/experiments.md` 進版控 | 進版控；根目錄 AGENTS §7.2 只規範 `output/`，不需例外 | D-35 |
| — | verify.py 同分問題 | 併入 T04-01 第 0 步；全系統只用 `api.sort_key`；修正後重算 D-15、D-34 | D-36、TASKS_A T04-01 |
