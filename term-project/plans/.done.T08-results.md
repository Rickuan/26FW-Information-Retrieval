# T08 結果總表（T08-03）與重現流程（T08-02）

> Task 與 DoD 見 [TASKS_SHARED](../docs/specs/TASKS_SHARED.md)；評估協議見 [CONTRACTS §10](../docs/specs/CONTRACTS.md#10-評估協議)；主表參數見 [CONTRACTS §6](../docs/specs/CONTRACTS.md#6-排序模型定義) 與 D-19～D-21；檢定設定見 D-26、D-35；交接方式見 D-05／[CONTRACTS §1.1](../docs/specs/CONTRACTS.md#11-交接產物的版控)。
> 程式：`rank_experiments.py`（T08-03，新增 `rank-report results`）、`reproduce.py`（T08-02）及其 `*.test.py`。兩個 task 在同一個分支 `feat/term-project-T08-reproduce-and-results-draft` 進行、開一個 PR（`term-project/AGENTS.md`：一個 epic 一個 PR），T08-03 先做。

## Task Tracking（⏳ 待辦／🚧 進行中／✅ 完成）

| Task | 項目 | 狀態 | Commit 規劃 / hash |
|---|---|---|---|
| T08-03 | CONTRACTS §2 新增「結果總表」；DECISIONS 新增 D-41（§3 的 1～5 項） | ✅ 未 commit | `📝 doc(contracts): register results table`、`📝 doc(decisions): D-41 results table` |
| T08-03 | config：`[rank_report] qe_runs`、`[paths] results_report`（同步 SCHEMA） | ✅ 未 commit | `🔧 chore(config): results table runs` |
| T08-03 | `rank-report results`：兩組 family 檢定、CSV＋Markdown（fixture 測試） | ✅ 未 commit | `♻️ refactor(rank-report): family-aware model_table`、`✨ feat(rank-report): results table` |
| T08-03 | WANDS 產表 → `docs/reports/results.md` | ✅ 未 commit | `📝 doc(reports): results table` |
| T08-02 | D-05 定案：CONTRACTS §1.1、DECISIONS D-05、`term-project/AGENTS.md` 補充規則加例外說明（根目錄 AGENTS.md 不改） | 暫不實作，待 D-05 定案 | `📝 doc(contracts): D-05 track formal LLM cache`、`📝 doc(agents): output exception for LLM cache` |
| T08-02 | `term-project/.gitignore` 例外（以 `git check-ignore -v` 驗證，根目錄 `.gitignore` 只在必要時改）；加入 `output/cache/llm/`（§2.2） | 暫不實作，待 D-05 定案 | `🔧 chore(gitignore): track formal LLM cache`、`🔧 chore(data): add formal LLM cache` |
| T08-02 | 前置檢查（原始檔、LLM 快取、demo 快取防呆）（fixture 測試） | ✅ 未 commit | `✨ feat(reproduce): preflight checks` |
| T08-02 | 七步流程、跳過與 `--force`、參數對應與 CLI 等價（fixture 端對端測試） | ✅ 未 commit | `✨ feat(reproduce): pipeline`、`🧪 test(reproduce): zero-API guard and CLI parity` |
| T08-02 | README「重現」章節（「新 clone」章節待 D-05）；乾淨目錄驗證記入 PR；DECISIONS D-42 | ✅ 未 commit | `📝 doc(readme): reproduce`、`📝 doc(decisions): D-42 reproduce` |
| 收尾 | 歸檔 `.done.T08-results.md` | ⏳ | `🚚 doc(plan)` |

## 0. 現況（2026-12-23 實測，暖機後、同一台機器）

- 7 個 run 都已存在：4 個排序模型 run（`[rank_report] model_runs`）與 `wands__bm25__{rocchio__lam06, rm3__lam05, llm_v1__lam05}`，meta 中的 `extra.lambda` 與 `[qe]` 的 λ 一致。
- 重跑結果與現有產物逐位元組相同：`data build` 的三個檔、`rank_models.csv`、LLM run（以 `--postprocess-only` 重產擴展檔後再跑）；Rocchio、LLM 擴展檔除了 `meta.ts` 以外相同。
- 耗時：data build 4.5 s；index build 約 16 s（efficiency.csv）；4 個 run 各 0.4 s；Rocchio 2.3 s、RM3 1.4 s、LLM 後處理 1.1 s；每個 QE run 2.5 s；`eval`（7 個 run）19 s；`rank-report models` 15 s（大部分時間花在 ranx 的 numba 編譯）。
- 正式 LLM 快取：480 個 json、約 2 MB。

## 1. T08-03 結果總表（先做）

**範圍**：4 個排序模型與 3 個主表 λ 的 QE run，共 7 列；不含消融與敏感度分析。run 清單明確列在 config（比照 D-40，避免推斷時混入其他 run）：`[rank_report] model_runs`（已有）加上新增的 `qe_runs`。

**作法**：新增 `rank-report results` 動作，與 `models` 共用計算與輸出程式碼，`models` 的行為與產物維持不變。
- 把 `model_table()` 改成接受 `families: {名稱: [run...]}`；`models` 只傳一個 family，以測試確認 `rank_models.csv` 在改寫前後逐位元組相同。
- 指標與檢定一律呼叫 B 的工具：`evaluate_run()`、`evaluate_condensed()`、`significance_test()`；設定由 `eval_settings()` 讀取。與 `models` 相同，在記憶體中計算，不覆寫 B 的 `metrics.csv`。
- 主表參數防呆：QE run 的 meta 必須符合 `extra.model = bm25`、`extra.lambda` 等於 `[qe] lambda_{method}`，且 `analyzer_ver` 與其他 run 相同；任一項不符就報錯（AGENTS：主表不得使用 §6 以外的參數）。

**顯著性與 Holm 分組**：baseline 一律為 BM25。每個指標（nDCG@10、Recall@100、MAP）分兩個 family：排序模型（vsm、bm25f_a、bm25f_b）與 QE（rocchio、rm3、llm），m = 3＋3；judged@10 只描述、不檢定（同 D-35）。表下註明共 18 個檢定、未做全域校正。考慮過、未採用的選項：
- 每個指標一個 family、6 個 run 一起（m = 6）：排序模型的 adj p 會與 D-35 的主表不同。
- 全表一個 family（m = 18）：與 D-35 不一致，檢定力過低。
- 另加 LLM 對 PRF 的比較：超出 RQ1，留給報告的分析段。

**版面**：單一表格，欄位與 `rank_models.md` 相同（nDCG@10、Δ、adj p、Recall@100、Δ、adj p、MAP、Δ、adj p、judged@10、Δ judged@10）。列順序：BM25（baseline）→ 分隔列「排序模型」：VSM、BM25F-a、BM25F-b → 分隔列「QE（BM25 + λ）」：Rocchio（λ=0.6）、RM3（λ=0.5）、LLM（λ=0.5）。`*` 表示 adj p < α，各 family 分別校正。

**condensed-list 對照列**：7 個 run 都列出、不檢定，表下說明與 D-35 (2) 相同。QE 最容易受到「撈到的文件未標註」影響（CONTRACTS §9-4），這一列能輔助判讀，但結論仍以標準評估為準。

**輸出**：
- `{eval_dir}/tables/results.csv`：長格式，欄位為 `run_name,family,metric,value,delta,raw_p,adj_p,is_sig`（比 `rank_models.csv` 多一欄 `family ∈ {baseline, model, qe}`）。
- `results.md`：同一份 Markdown 寫到 `{eval_dir}/tables/` 與 `[paths] results_report`（`docs/reports/results.md`，進版控；比照 D-35 (4)，根目錄 AGENTS §7.2 只規範 `output/`）。
- Markdown 的附註只放 `analyzer_ver`、LLM 的 model／prompt_ver 與 λ，**不放 git hash 或時間戳**。原因是乾淨目錄（`git archive` 匯出）中沒有 git 資訊，必須讓輸出可以逐位元組比對。
- 重新產生：`uv run python src/main.py rank-report results`（加 `--fixture` 時須搭配 `--out-dir`）。
- 登錄 CONTRACTS §2，先改契約再改程式。

**測試（fixture）**：(1) 每個 family 各自校正，m 為 3＋3；(2) 排序模型 family 的列與 `models` 的輸出相同；(3) QE run 的 λ 不符時報錯；(4) `qe_runs` 名稱不合 CONTRACTS §4 或 model ≠ bm25 時報錯；(5) Markdown 不含 git hash；(6) `rank_models.csv` 迴歸測試。QE 使用 fixture 的擴展檔（`fixtures/expansions/`）。

**落差（實作）**：(1) `--fixture` 的 QE 結果改為以 fixture 索引＋擴展檔、依 `[qe]` λ 在記憶體中組合（B 的 `qe.compose`），不讀 `fixtures/runs/`：那裡只有 Rocchio 一個 QE run，且 meta 的 `analyzer_ver` 為 stub 版；meta 核對另以測試中寫出的 7 個 run 驗證。(2) meta 核對另加 `extra.qe` 等於方法、LLM run 的 config 快照中 `[llm] model`／`prompt_ver` 與目前設定相同。(3) `--out-dir` 指定時只寫該目錄，不更新 `docs/reports/results.md`。**驗證**：排序模型列與 `rank_models.csv` 逐欄相同；同一指令重跑逐位元組相同；`rank_models.csv`／`.md` 在重構前後逐位元組相同；全部測試通過。

## 2. T08-02 `reproduce` 子命令（T08-03 之後）

`uv run python src/main.py reproduce [--force] [--check]`：`--check` 只執行前置檢查。在同一個 process 中依序呼叫各模組的公開函式並明確傳入 `cfg`，不另開 subprocess；每一步印出步驟名稱、耗時與產物；任何一步失敗就停止，回傳非 0，並印出「哪一步、原因、怎麼修正」。

| 步驟 | 呼叫 | 跳過條件 | 失敗時的訊息（例） |
|---|---|---|---|
| 0 前置檢查 | — | — | 缺 `dataset/raw/*.csv` 或 `git hash-object` 與 README 不符 → 依 README §2 下載；`[qe] llm_cache_dir` 不存在、為空，或路徑含 `llm_demo` → 見 §2.2 |
| 1 data build＋validate | `data.build`、`data.validate` | 不跳過（4.5 s；輸出逐位元組相同，下游的 sha 檢查仍然有效） | validate 有 FAIL → 列出 FAIL 項目 |
| 0（續）LLM 快取完整性 | B 的 `cache_key`／`render_prompt` 逐 query 計算 key（併入步驟 0） | — | 「缺少 LLM 正式快取：`<llm_cache_dir>` 缺 N/480 筆」→ 見 §2.2；**在建索引之前**就停止 |
| 2 index build | `index.build_from_corpus` → `save` | 索引目錄存在，且索引 meta 記錄的 corpus sha256 與目前的 corpus 相同 | sha 不同 → 自動重建，並印出原因 |
| 3 排序模型 run | `runs.run_grid(only=model_runs)` | 沿用 `grid_status`（T04-03） | — |
| 4 擴展檔 | B 的 `RocchioExpander`／`RM3Expander.expand_batch`；`build_llm_expansions_from_cache` | 不跳過（共約 5 s） | — |
| 5 QE run | B 的 `run_qe(lam=[qe] λ)`，run 名稱取自 `qe_runs` | 不跳過（共約 8 s） | — |
| 6 eval | B 的 `evaluate_runs`＋`write_per_query_csv`／`write_metrics_csv`／`format_markdown_table`（同 `eval` 子命令預設：掃描 runs_dir） | 不跳過 | — |
| 7 總表 | `rank-report results`（§1） | 不跳過 | QE run 的 λ 不符 → 報錯 |

**參數對應**：config 轉成 B 函式參數的對應（fb_docs、fb_terms、gamma、feedback_model、keywords_weight、prompt 路徑、擴展檔預設檔名、eval 設定）由 `reproduce.py` 自行處理，不依賴 B 另外提供函式。以 fixture 測試確認步驟 4～6 的輸出與對應 CLI（`qe rocchio`／`rm3`／`llm-generate --postprocess-only`／`run`、`eval`）相同；擴展檔比對時忽略 `meta.ts`。

### 2.1 零 API 呼叫與 demo 快取隔離

- `reproduce.py` 不匯入 `OpenAICompatClient`、`CachedLLMClient`、`generate_batch`，也不匯入 `web.py`／`demo_qe.py`；LLM 只走 `build_llm_expansions_from_cache`（等同 `llm-generate --postprocess-only`）。
- 所有快取與擴展檔路徑都經過 B 的 `ensure_not_demo_cache()` 檢查；不需要 API key。
- 測試：把 `OpenAICompatClient` 換成「一被建立就失敗」的版本、清除 API key 環境變數，端對端流程仍然要通過；另外在 `llm_demo/` 放一個哨兵檔，確認它沒有被讀取，也沒有新增檔案。

### 2.2 LLM 快取與 D-05（D-05 尚未定案：本節的版控項目暫不實作）

- **位置**：沿用 `[qe] llm_cache_dir`（已存在），不新增設定鍵。目前由使用者把快取放到該位置；README「重現」以中性寫法說明取得方式，並註明交接方式尚未定案。
- **缺少快取時的訊息**（已實作）：說明缺少快取與筆數、快取應放的位置（config 中的路徑），取得方式見 README「重現」；並註明 reproduce 不會呼叫 API、不會改讀 demo 快取。
- **若 D-05 定案為「只把 `output/cache/llm/` 放進 repo」，屆時要做的事**：
  - **`.gitignore`**：`term-project/.gitignore` 把 `output/` 改成 `output/*` → `!output/cache/` → `output/cache/*` → `!output/cache/llm/`，並保留 `output/cache/llm_demo/`。根目錄 `.gitignore` 也有 `output/` 與 `**/output/`；以 `git check-ignore -v` 驗證：`output/cache/llm/*.json` 不被忽略，`output/cache/llm_demo/`、`output/expansions/`、`output/runs/` 等仍被忽略。只有在 `git check-ignore -v` 證實根目錄的規則擋住 term-project 的例外時，才修改根目錄 `.gitignore`，且只加最少的例外行；驗證輸出記入 PR。
  - **加入快取前的檢查**：480 個檔都在（`reproduce --check` 通過）；檔案內容不含 API key（搜尋 key 的環境變數值與 `api_key` 欄位）。這個 commit 只有資料檔，屬於 AGENTS Part I §4 的大型資料檔豁免（行數與檔案數）。
  - **文件同步**：CONTRACTS §1.1 狀態改為 ✅ 並寫明採方案 (a) 的縮小版（只放快取）；DECISIONS D-05 改為 ✅，並在決策紀錄追加理由；README「新 clone 的 repo：取得擴展檔」章節改為以 `--postprocess-only` 從 repo 內的快取產生；`term-project/AGENTS.md` 的補充規則加上例外說明（`output/cache/llm/` 為正式 LLM 快取，重產需要付費 API 呼叫，因此進版控；其餘 `output/` 仍依根目錄 AGENTS §7.2 不進版控）。根目錄 AGENTS.md 不修改。
  - **擴展檔不放進 repo**：幾秒內就能重產，而且每次重產 `meta.ts` 都會變，放進版控會讓工作目錄一直出現變更。

### 2.3 跳過與 `--force`

- 只有建索引與排序模型 run 會跳過，沿用既有機制（索引比對 corpus sha256、run 沿用 `grid_status`）；其餘步驟每次都重跑。全部重跑也只要約 35 s，而要可靠地跳過，需要另外比對擴展檔的參數與 QE run 的 k1／b（QE run 的 meta 沒有記錄這兩個值），省下的時間不值得這些程式碼。
- `--force`：重建索引並重跑 4 個排序模型 run，等於全部重跑。

### 2.4 測試與驗證

- **fixture 端對端測試**（暫存目錄；cfg 的 `output/` 路徑改指向暫存目錄；LLM 快取在測試中由 `fixtures/llm/mock_responses.json` 寫成正式快取格式）：(1) 跑完後產出總表；(2) 第二次執行時跳過索引與排序模型 run，`--force` 時全部重跑；(3) 缺原始檔時在步驟 0 停止，而且沒有產生任何產物；(4) 缺一筆快取時在步驟 0 停止，訊息中列出缺少的筆數；(5) 快取路徑含 `llm_demo` 時拒絕執行；(6) §2.1 的零 API 測試；(7) 步驟 4～6 與 CLI 輸出相同。
- **WANDS 乾淨目錄驗證**（結果記入 PR）：
  1. `git archive HEAD term-project | tar -x -C <scratch>`，然後 `uv sync --locked`；把 LLM 快取手動複製到暫存目錄的 `[qe] llm_cache_dir`。
  2. 照 README §2 下載 WANDS 並核對 hash。
  3. 以 `env -u <api_key_env>` 執行 `reproduce`。
  4. `diff docs/reports/results.md <repo>/docs/reports/results.md` 必須沒有差異；`results.csv` 也與開發環境的版本相同；確認 `output/cache/llm_demo/` 不存在。
- **預估時間**：pipeline 約 1.5～2 分鐘（data 5 s＋index 16 s＋run 2 s＋擴展檔 5 s＋QE 8 s＋eval 20 s＋總表 15～20 s，加上 numba 初次編譯）。乾淨環境另需 `uv sync` 約 1～3 分鐘與 nltk 停用詞下載，合計約 5 分鐘（不含下載 WANDS）。
- **落差（實作）**：(1) 快取完整性檢查併入步驟 0（以 `query.csv` 計算 key、不寫檔），`--check` 也能檢查，且同樣在建索引之前停止；(2) 原始檔的預期 blob SHA-1 放在新增的 `[data] raw_blob_sha1`（不 hardcode；以 Python 計算，`git archive` 匯出的目錄沒有 .git 也能核對）；(3) LLM prompt 路徑取自 B 的 `qe llm-generate` parser 預設值，避免與 CLI 不一致；(4) `rank_experiments.write_results(cfg)` 為總表的程式入口；(5) `main.test.py` 原把 reproduce 當骨架（預期「尚未實作」），改為列入已實作，「尚未實作」改以不存在的模組驗證（規格變更，同 `e013ea1` 的前例）；(6) `--force` 重建時會刪除整個索引目錄，含 `verify pyserini` 的索引（README 已註明）。
- **驗證結果（2026-12-23）**：程式尚未 commit，因此以 `git archive HEAD` 匯出後再覆蓋 7 個未 commit 的檔案；WANDS 由本機 `dataset/` 複製（步驟 0 核對 blob SHA-1 一致）；快取手動複製 480 筆；`env -u LLM_API_KEY` 下執行，約 100 s 完成；`results.md` 與 repo 的版本逐位元組相同、`results.csv` 與開發環境相同、`llm_demo/` 不存在。

## 3. 決定

| # | 事項 | 決定 | 原因 |
|---|---|---|---|
| 1 | Holm 分組 | 每個指標兩個 family（排序模型／QE），m = 3＋3 | 分別對應 RQ3 與 RQ1；排序模型的 adj p 與 `rank_models.csv` 相同，報告數字不互相矛盾 |
| 2 | 總表版面與列順序 | 單一表格加兩個分隔列，欄位同 `rank_models.md` | 讀者可在同一張表比較全部方法，格式與 T04-01 一致 |
| 3 | condensed-list 對照列 | 保留，7 個 run 都列、不檢定 | QE 受未標註文件影響最大，對照列有助判讀；不檢定以免被當成主指標（D-35） |
| 4 | 輸出位置；契約 | CSV＋Markdown 放 `output/eval/tables/`，Markdown 另寫到 `docs/reports/results.md`（進版控）；登錄 CONTRACTS §2 | 版控中的 Markdown 是重現驗收的比對基準；T08-01 報告會讀這份表 |
| 5 | QE run 清單 | 放 `[rank_report] qe_runs`，λ 只來自 `[qe]`，以 meta 核對 | λ 只有一個出處；不寫進 `[[experiments]]`，以免 λ 寫兩份 |
| 6 | 參數對應 | 由 `reproduce.py` 自行處理，以 fixture 測試確認輸出與 CLI 相同 | 不依賴另一個模組新增函式；等價測試防止與 CLI 的行為不一致 |
| 7 | 顯著性的引用 | 報告的顯著性一律引用 T08-03 總表；`summary.md` 的 Holm 校正範圍不在本計畫處理 | 總表的 family 定義明確且與 D-35 一致 |
| 8 | 跳過策略 | 只跳過建索引與排序模型 run；`--force` 全部重跑 | 沿用既有機制；其餘步驟全部重跑只要約 35 s |
| 9 | D-05 | **暫不實作，待 D-05 定案**；屆時若採：只把 `output/cache/llm/` 放進 repo；`.gitignore` 例外以 `git check-ignore -v` 驗證；同步更新 CONTRACTS §1.1、DECISIONS D-05、README，例外說明寫在 `term-project/AGENTS.md`（根目錄 AGENTS.md 不改）；根目錄 `.gitignore` 只在證實必要時加最少的例外行 | D-05 尚未定案；若採此方案，理由為快取只有約 2 MB、重產需要付費 API 呼叫，擴展檔可在幾秒內重產，`llm_demo/` 一律不放 |
| 10 | 是否重產 `rank_models` 與 `experiments.md` | 不重產 | 不在 DoD 內；`experiments.md` 含 git hash，重產後無法逐位元組比對 |
| 11 | 驗收標準 | `docs/reports/results.md` 逐位元組相同；若跨機器出現浮點差異，改為比對 CSV 數值（誤差 ≤ 1e-6） | 同一台機器上的實測輸出完全可重現；跨機器保留合理容差 |
