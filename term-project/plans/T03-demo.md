# T03 Web demo（成員 A）

> 任務與 DoD 見 [TASKS_A](../docs/specs/TASKS_A.md)（T03-01～T03-05）；介面見 [API.md](../docs/specs/API.md)；快取隔離見 [CONTRACTS §9-7](../docs/specs/CONTRACTS.md#9-技術注意事項)；替代品見 [CONTRACTS §8](../docs/specs/CONTRACTS.md#8-ab-交接表與接合點)。
> 程式：`src/qe_ir/web.py`（UI＋查詢服務）、`src/qe_ir/demo_qe.py`（轉接層）與各自的 `.test.py`。框架 Streamlit（D-29），不需要 `src/templates/`。分支：`feat/term-project-T03-demo`。

## Task Tracking（⏳ 待辦／🚧 進行中／✅ 完成）

| # | 項目 | 依賴 B | 狀態 | Commit 規劃 / hash |
|---|---|---|---|---|
| 0 | D-29 記入 DECISIONS；TASKS_A：T03-01 DoD 改寫、T03-02 併入 T03-01、T03-05 註明「由欄位清單涵蓋」、T03-06 標「暫緩」；OVERVIEW 加分表 #11 標為已併入 | — | ✅ | `📝 doc(decisions): record D-29 streamlit`（待 commit） |
| 0 | `web` 分組加入 streamlit，`[tool.uv] default-groups` 加 `web`；uv.lock | — | ✅ | `🔧 chore(deps): add streamlit to web group`（待 commit） |
| 1 | API.md 新增 `engine.doc(docid)`（先於程式） | — | ✅ | `📝 doc(api): add doc(docid)`（待 commit） |
| 1 | `doc()`：契約測試（`EngineContract`）＋ stub ＋正式引擎 | — | ✅ | `✨ feat(api): implement doc(docid)`（api、stub、rank、testing、api.test）、`🧪 test(rank): doc corpus errors`（rank.test）（待 commit） |
| 2 | 後端（引擎／queries／qrels 載入、`[demo]` 設定與欄位清單）＋依清單的多欄版面＋`demo` 子命令啟動 | 否 | ✅ | `✨ feat(web): service and layout`（config.toml、config.py、web.py、main.test.py）、`🧪 test(web): settings, service and page smoke`（web.test.py）（待 commit） |
| 3 | BM25／BM25F 欄＋卡片下方的跨欄名次 | 否 | ✅ | `✨ feat(web): baseline columns and cross-column ranks`（web.py、web.test.py，167 行，合併為一個）（待 commit） |
| 4 | WANDS 下拉選單＋標註徽章＋各欄 nDCG@10（原 T03-02，已併入必做） | 否 | ✅ | `✨ feat(web): wands queries, labels and ndcg`（web.py、web.test.py，154 行）（待 commit） |
| 5 | 展開看 `explain()` 分數拆解（T03-04） | 否 | ✅ | `✨ feat(web): explain breakdown`（web.py、web.test.py）（待 commit） |
| 6 | 轉接層（假 B）＋Rocchio／LLM 欄＋即時 LLM 失敗處理＋詞高亮與權重（T03-03） | 假檔 | ✅ | 第 1 段已 commit；拆檔 `🚚 refactor(web): move qe adapter to demo_qe`（web.py、demo_qe.py、兩個 test、CONTRACTS）；第 2 段 `✨ feat(web): live llm failure and demo cache isolation`（demo_qe.py、demo_qe.test.py、config.toml、config.py）、`✨ feat(web): term highlight and weights`（web.py、web.test.py）（待 commit） |
| 6b | 回饋調整：三欄（第一欄切換 BM25／BM25F-b）、標註圓點、跨欄名次移入卡片、（無描述）、修下拉選單 bug | 否 | ✅ | `🐛 fix(web): reset wands dropdown after manual submit`、`✨ feat(web): three-column layout with switchable first column`、`📝 doc(tasks): update T03-01 DoD for three columns`（待 commit） |
| 7 | J2：轉接層改接 B 的實作；手動檢查；README。**註**：拿到 B 的 LLM 擴展檔前，WANDS query 的 LLM 欄顯示「缺少 LLM 擴展檔」錯誤，屬預期行為 | B merge | 🚧 | `✨ feat(web): wire real qe`、`📝 doc(readme): demo` |
| 收尾 | 歸檔 `.done.T03-demo.md` | — | ⏳ | `🚚 doc(plan): archive T03 plan` |

## 1. 範圍與順序

- **必做 T03-01**：輸入 query → 依 `[demo] columns` 清單並排顯示，預設三欄：BM25／BM25F-b（第一欄內下拉切換，預設 BM25）、Rocchio、LLM（QE 欄皆以 `bm25` 計分，不隨第一欄切換）。每張商品卡片展開後顯示它在其他（目前顯示的）欄的名次（如「其他欄：Rocchio #5｜LLM —」），WANDS 與自由輸入的 query 都適用。WANDS query 可從下拉選單選取，卡片標題前有標註圓點，各欄顯示 nDCG@10（原 T03-02 併入必做）。WANDS query 的 QE 欄讀評估用擴展檔（LLM 部分即來自正式快取）；自由輸入 → Rocchio 即時 `expand()`、LLM 即時呼叫（只寫 demo 快取）。自由輸入的文字若（去空白、轉小寫後）等於某個 WANDS query，視為該 qid。
- **加分依序 T03-04 → T03-03**；T03-05 改為「由欄位清單涵蓋」（必做已有 BM25F 欄），不另外做切換功能；T03-06（延遲顯示）**暫緩**。
- **實作順序**：`doc(docid)` → 後端與版面 → BM25／BM25F 欄＋跨欄名次 → WANDS 下拉與標註 → explain 拆解 → Rocchio／LLM 欄（接假資料）→ B merge 後做 J2。#1～#5 完全不碰 B；#6 只碰假檔。
- **TASKS_A T03-01 新 DoD**：依 config 欄位清單並排顯示（預設三欄：BM25／BM25F-b 欄內切換、Rocchio、LLM），每張卡片展開後顯示它在其他欄的名次；WANDS query 下拉選單、標註圓點（🟢 Exact／🟠 Partial／🔴 Irrelevant／⚪ 未標註）與各欄 nDCG@10（以 B 的評估工具計算），fixture query 上標註與 nDCG@10 正確；以 fixture 索引＋假 expansion jsonl＋stub `expand()`＋Mock LLM client 本機啟動，`streamlit.testing`（`AppTest`）smoke test 通過；480 個 WANDS query 的 LLM 欄讀正式快取；非 WANDS query 觸發即時呼叫並只寫入 demo 快取，正式快取未被寫入（CONTRACTS §9-7）；即時 LLM 失敗或逾時只影響 LLM 欄並顯示錯誤，不寫入任何快取；框架依 D-29（Streamlit）；`uv run python src/main.py demo` 啟動。

## 2. `engine.doc(docid)`（API 新增；CONTRACTS §5-1 不改）

- **語意**：回傳該商品在 corpus.jsonl（CONTRACTS §2）的原始欄位 `{"id", "name", "class", "category", "description", "features"}`（新 dict，不含 `contents`），**僅供顯示**；計分與統計仍只走既有介面。未知 docid → `KeyError`（同 `doc_vector`）。
- **stub**：建構時已讀 corpus，直接回傳。**正式引擎**：索引 meta 已記錄 corpus 路徑與 sha256 → 第一次呼叫時延遲載入並比對 sha256，不符時 raise（不改索引格式、不需重建）；記憶體中建索引（`corpus_path` 有給）時直接用該 corpus。
- **契約測試**：`EngineContract` 新增：fixture 每個 docid 的回傳與 `load_corpus()` 相同；未知 docid → `KeyError`；改動回傳值不影響下次呼叫。
- **流程**：第 1 步依 CONTRACTS §5-6 先改 API.md，再改契約測試與程式。

## 3. 架構與資料流（Streamlit）

```
st.form（WANDS 下拉 ＋ 自由輸入 ＋ 送出）
  └─ submit → 1. 依 [demo] columns 逐欄計算 top-1000（LLM 放最後，`st.spinner` 提示）
                 SearchService.column(col, text, qid) → {status, ranked, terms, source, ndcg10?, error?}
                   bm25 / bm25f_a / bm25f_b → engine.search_text(text, model)
                   rocchio → QEAdapter.rocchio(text, qid) → (orig, expansion) → compose(λ_rocchio) → engine.search(·, "bm25")
                   llm     → QEAdapter.llm(text, qid)     → 同上（λ_llm）
              2. rank_index = {col: {docid: 名次}}（各欄 top-1000）
              3. st.columns(n)；可切換的欄先畫下拉選單，決定目前顯示的方法（跨欄名次與 nDCG 只看這幾欄）
                 各欄 top_k 張卡片：圓點、名次、name、分數；展開 → doc() 欄位、其他欄名次、explain() 表
```

- **web.py 分三層**：純函式的查詢服務（不 import streamlit，可直接 unittest；轉接層在 `demo_qe.py`）；`app()` 只負責 UI；`run(args)` 給 `main.py demo`，以 `python -m streamlit run src/qe_ir/web.py --server.port …` 啟動子程序（streamlit 未安裝時提示 `uv sync --group web` 並回傳非 0）。
- **欄位清單**：`[demo] columns`，每個元素一欄：方法名稱，或方法清單（同欄下拉切換，第一個為預設，只能放 `api.MODELS`）；方法為 `api.MODELS`（不加 QE）或 `rocchio`／`llm`（`bm25` 計分）；預設 `[["bm25", "bm25f_b"], "rocchio", "llm"]`。送出時所有方法都計算，切換只換顯示。BM25F 欄用 b 變體（已定案；主表 nDCG@10 0.7569，a 為 0.7389）。未知欄位名稱在啟動時報錯。
- **跨欄名次**：取各欄的 top-1000（與 nDCG 共用、深度讀 `[output] depth`），不只畫面上的 top_k，因此「—」表示該欄沒有檢索到（分數 0 或超過深度）；失敗的欄顯示「LLM ✕」。純函式 `cross_ranks(docid, rank_index, exclude=col)` 產生，可直接單元測試。
- **狀態**：引擎、queries、qrels、擴展檔索引以 `st.cache_resource` 只載入一次；**成功**的欄結果存 `st.session_state`（key = text, qid, col），展開／互動造成的 rerun 不重算、不重呼叫 LLM；只有按送出才重新查詢。
- **設定 `[demo]`**（A 的區段）：`engine = "stub"|"index"`、`qe_impl = "fake"|"b"`、`rocchio_expansion`、`llm_expansion`（擴展檔路徑）、`llm = "mock"|"live"`、`llm_timeout_s`（建議 15）、`top_k`（10）、`port`。λ 讀 `[qe] lambda_rocchio`／`lambda_llm`（B 分支已定 0.6／0.5）；缺值時暫用 0.5 並在欄標題標示「λ 未定」。
- **nDCG@10**：用成員 B 的評估工具（T06-02，已在 main）`evaluate.evaluate_run({qid: top-1000}, {qid: qrels[qid]})`，不另寫指標；分級映射同評估流程（`[eval]`）。
- **標註圓點**：卡片標題最前面 🟢 Exact／🟠 Partial／🔴 Irrelevant／⚪ 未標註；頁面上方附圖例；自由輸入的 query 沒有 qrels，不顯示圓點與 nDCG。

## 4. 轉接層（`demo_qe.py`；介面對齊 B 分支 `38526d2`）

| 接點 | B 分支目前寫法（參考，非契約） | B merge 前（`qe_impl = "fake"`） |
|---|---|---|
| Rocchio | `prf.RocchioExpander.from_config(engine, cfg)`；`.expand(query: str, *, nonrel_docids=()) -> (orig, expansion)`（皆正規化、總和 1） | 同名方法的 stub 類別：`expand()` 回傳 `(orig, orig)`（CONTRACTS §8 替代品） |
| 擴展檔 | `qe.load_expansions_jsonl(path, *, expected_analyzer_ver=None) -> list[§3 紀錄]`（拒讀 `llm_demo` 路徑、null qid、analyzer_ver 不符） | 同簽名的暫代讀檔函式，讀 `fixtures/expansions/{rocchio,llm}__fixture.jsonl` |
| 即時 LLM | `llm.expand_query_live_for_demo(query, client, *, model, prompt_template, prompt_ver, demo_cache_dir, params, keywords_weight, top_n, max_retries) -> §3 紀錄（qid=None）`；client 為 `OpenAICompatClient(api_key, base_url, timeout=)` 或 `MockLLMClient` | 同簽名的暫代函式：讀 `fixtures/llm/mock_responses.json`，expansion = `analyze(raw)` 一次後正規化（與 fixture llm jsonl 一致），成功才寫 `llm_demo/`；可注入失敗／逾時 |
| composer | `qe.compose(orig, expansion, lam) -> dict`（任一邊空 → 回傳另一邊） | 同簽名、同邊界行為的暫代函式 |

- 轉接層統一回傳 `(orig, expansion, source)`；`source` ∈ 擴展檔／即時／mock，供 UI 顯示。UI 不直接 import B 的模組；`qe_impl = "b"` 時才延遲 import `qe_ir.prf`／`qe`／`llm`。
- J2 只改 `qe_impl = "b"` 的分支與 `[demo]` 路徑，刪除暫代函式；測試換成 B 的 `MockLLMClient.from_fixture`。

## 5. 即時 LLM 失敗或逾時（只影響 LLM 欄）

- **逾時**：建立 client 時直接帶 `timeout = llm_timeout_s`、`max_retries = 0`，呼叫同步進行。不另開 thread 做逾時，因為逾時後背景 thread 若稍後成功，仍會寫入 demo 快取。
- 轉接層捕捉所有 `Exception`，回傳 `status = error|timeout`＋簡短訊息（不含 API key 或堆疊）；該欄以 `st.error` 顯示，BM25／Rocchio 欄照常。
- **不寫入任何快取**：失敗結果不存 `session_state`、不用 `st.cache_data` 包 LLM 呼叫（避免記住錯誤）；B 的 `CachedLLMClient` 只在成功後寫 `llm_demo/`；正式快取永遠不寫。再按一次送出即重試。

## 6. 效能估計（2026-12-19 本機 WANDS 實測）

- 啟動：開正式索引 1.2 s＋`doc()` 首次載入 corpus 0.5 s＋擴展檔／qrels < 0.5 s＋ranx/numba 預熱 1～數秒＋Streamlit 伺服器約 1～2 s → **約 4～7 s**。
- 每次送出（三欄，含第一欄可切換的兩個模型）：BM25／BM25F p50 0.7 ms；40 詞擴展 query 3 ms；`explain` < 1 ms；nDCG@10 每欄數 ms；即時 Rocchio < 50 ms；**即時 LLM 1～5 s**（上限 `llm_timeout_s`）。跨欄名次只是查表。因為名次要等所有欄都算完，畫面在全部欄算完後才一起顯示；最壞情況等候 `llm_timeout_s`，而且只發生在自由輸入時（WANDS query 讀擴展檔）。

## 7. 測試

- **`streamlit.testing.v1.AppTest`**：已確認 Streamlit 1.69.0（2026-12-21，Python ≥ 3.11）仍提供 `from_function(..., kwargs=)`、`run(timeout=)`、`selectbox`、`text_input`、`columns`、`expander`、`error`。以 `from_function` 傳入 stub 引擎＋fake 設定啟動；首次 `run` 的 timeout 調高（預熱）。
- **純函式（不需 streamlit）**：轉接層（三種來源的 `(orig, expansion)` 正規化總和 1；WANDS qid 走擴展檔、自由輸入走即時；mock 失敗／逾時回傳 error 而非 raise；暫存目錄驗證成功才寫 `llm_demo/`、失敗不寫、正式快取不變）；查詢服務（欄位清單解析與未知名稱報錯；BM25／BM25F 欄 = `engine.search_text`；跨欄名次正確、未檢索到顯示「—」、失敗欄另行標示；QE 欄 = compose 後 `engine.search`；explain 加總 = 顯示分數；nDCG@10 = `evaluate_run`；fixture 標註正確）。
- **AppTest smoke**：選 fixture query → 三欄出現、圓點與 nDCG 正確、卡片內有跨欄名次；切換第一欄不重新查詢、跨欄名次與 nDCG 跟著變；手動送出後重選同一 WANDS query 會查詢；自由輸入 → mock LLM 欄出現；注入 LLM 失敗 → 只有 LLM 欄有 `error`，其他欄有結果；空 query 不查詢。
- **手動檢查（J2 後於 WANDS，記入 PR）**：□ 啟動 < 10 s；□ 三欄版面與第一欄切換順手；□ 選 WANDS query，BM25 欄 top-10 = `wands__bm25__none__base.trec`；□ 四種圓點正確；□ 跨欄名次與各 run 檔一致；□ nDCG@10 與 `per_query.csv` 一致；□ 自由輸入 → `llm_demo/` 新增檔、`cache/llm/` 未變；□ 拔 API key／極短逾時 → 只有 LLM 欄錯誤且 `llm_demo/` 無新檔；□ 拆解加總 = 分數；□ 原詞／擴展詞顏色不同；□ 383 `minnestrista` 顯示「無結果」。

## 8. 決策紀錄與落差

- **D-29 Streamlit**（取代原 Flask 建議）：原生元件即可完成多欄、展開、下拉；用 `session_state`＋送出表單解決「每次互動重跑」；LLM 逾時以 `llm_timeout_s` 設上限，失敗只影響 LLM 欄；`AppTest` 讓 unittest 可行。代價：依賴較重（約 20 個套件），以 `default-groups` 讓 CI 安裝。
- **顯示用原文**：不改 CONTRACTS §5-1，改以 API 新增 `doc(docid)`（原 §8-3 的備案）。
- **三欄＋欄位清單**（2026-12-22 依回饋由四欄改）：BM25／BM25F-b 合成第一欄、欄內下拉切換；`[demo] columns` 的元素可為方法清單（同欄切換，第一個為預設，只能放排序模型，rocchio／llm 固定 bm25 計分）。送出時全部計算，切換只換顯示，跨欄名次與 nDCG 依目前顯示的欄。
- **T03-02 併入必做**：標註與 nDCG 是 demo 能說明 QE 效果的主要依據；nDCG 用 B 的工具，數字與報告一致。
- **跨欄名次用 top-1000**：只比 top_k 會讓多數卡片顯示「—」，看不出差異；top-1000 本來就要算（nDCG），不增加成本。
- **BM25F 用 b 變體**（2026-12-22 定案）：主表 nDCG@10 較高；改 a 只需改 `columns`。
- **T03-05 由欄位清單涵蓋**（2026-12-22 定案）：BM25F 已是必做欄，切換功能不再有額外價值。
- **文件修改時程**（2026-12-22 定案）：DECISIONS（D-29）、TASKS_A、OVERVIEW 在第 0 步修改，API.md 在第 1 步修改。
- **落差（回饋調整）**：徽章改為卡片標題前的圓點（🟢🟠🔴⚪），圖例在頁面上方；跨欄名次移入卡片展開內容（與 docid 同一行）；空 description 顯示「（無描述）」。修 bug：手動送出後下拉選單仍停在原 qid，重選同一 query 不觸發 `on_change`；改以送出鈕的 `on_click` 把下拉選單重設為未選取（AppTest 重現，修正前失敗）。
- **落差（第 6 步第 2 段）**：失敗的 LLM 欄結果仍保留在 `session_state` 供顯示到下次送出（否則展開卡片等互動會重呼叫 LLM）；它不是 LLM 輸出的快取，再按送出即重試。`[demo]` 新增 `llm_timeout_s`、`llm_demo_cache_dir`、`llm_prompt`。`qe_impl = "fake"` 沒有即時 LLM，`llm = "live"` 時 LLM 欄顯示錯誤（也作為 UI 失敗路徑的測試）。mock 模式同樣經過 demo 快取寫入；測試一律寫暫存目錄。WANDS query 若不在擴展檔中（fake 模式下皆如此）會走即時路徑。高亮套用到所有欄（排序模型欄只有原詞）。
- **落差（第 6 步第 1 段）**：擴展檔紀錄須 qid **且** query 文字都相同才採用（fixture 擴展檔 qid 0 是 "red sofa"，WANDS qid 0 是 "salon chair"，否則會誤配）；不符時走即時路徑。`[demo]` 新增 `qe_impl`、`rocchio_expansion`、`llm_expansion`、`llm`、`llm_mock_responses`（登記 SCHEMA），預設指向 fixture 假檔。`RealBTest` 在 main 上 skip；已在暫存目錄放入 B 分支 38526d2 的 `prf/qe/llm.py` 實跑通過。web.py 已達 647 行。
- **落差（第 5 步）**：`ColumnResult` 增加 `model`、`query`（實際送進 `engine.search` 的加權 query），排序模型欄改為 `engine.search(Counter(analyze(text)))`（與 `search_text` 定義相同），第 6 步 QE 欄存 compose 後的 query，拆解即用同一組。WANDS 480 query、BM25／BM25F-b 前 10 張卡片共 9580 筆拆解，加總與分數最大差 2.8e-14。
- **落差（第 4 步）**：下拉選單放在表單外，選取後填入輸入框並立即查詢（不必再按送出）。徽章與跨欄名次同放卡片下方一行。新增 `warm_up()`：啟動時以第一個 query 完整跑一次（ranx 編譯、計分陣列、`doc()` 載入 corpus），否則第一個查詢需 1～2 s；啟動因此約 5 s。qrels 中沒有相關文件的 query（366）另行提示。WANDS 480 query 上 BM25、BM25F-b 的 nDCG@10 與 `per_query.csv` 逐筆相同（誤差 ≤ 1e-6）。
- **落差（第 3 步）**：兩個 commit 合併為一個（同一檔案、共 167 行，跨欄名次與欄結果結構無法分開測試）。商品原文與 query 顯示前做 Markdown 跳脫（`$`、`*` 等），計畫未列。WANDS 480 query 上 BM25、BM25F-b 欄的完整 1000 名與 run 檔逐筆相同。
- **落差（第 2 步）**：`[demo]` 本步只加 `engine`、`columns`、`top_k`、`port`（登記 SCHEMA），QE 相關鍵到第 6 步再加。啟動命令加 `--server.address localhost`：Streamlit 預設聽所有介面並向外查詢本機的外部 IP，本機 demo 不需要。`main.test.py` 原本把 `demo` 列為「尚未實作」，因規格（T03 實作）改列為已實作。
- **落差（第 1 步）**：正式引擎除了比對 sha256，也檢查 corpus 的 docid 集合與索引相同；錯誤一律 `RuntimeError`（已寫入 API.md）。WANDS 實測：首次 `doc()` 0.47 s。
- **落差（第 0 步）**：OVERVIEW 加分表 #11 不刪除，改以刪除線標「已併入必做 T03-01」，避免後續編號（TASKS_A／TASKS_B 以 #編號引用）全部位移。
- **落差（第 7 步 J2，2026-12-23）**：Rocchio 欄改用 B 的實作＋本機 `qe rocchio` 重產的正式擴展檔（480 query 名次與 nDCG@10 與 `wands__bm25__rocchio__lam06` 逐筆相同；重產 run 的 nDCG@10 0.7223、RM3 0.7293 與 B 報告一致）；`llm_expansion` 指向 B 的正式檔名，檔到位即生效。擴展檔不存在時 demo 照常啟動：Rocchio 改即時 `expand()`；**WANDS query 在 LLM 擴展檔中沒有紀錄（不存在或缺該 query）時，mock／live 一律不走即時，LLM 欄顯示錯誤**（status `missing`，區分兩種原因，只顯示取得方式、不顯示重試；取代第 6 步「會走即時路徑」）。測試 helper 固定用 fixture＋`fake`，不依 config 的 J2 設定。
- **轉接層**拆至 `demo_qe.py`（2026-12-22；web.py 達 647 行），CONTRACTS §1 檔案表已加列（負責人 A）。

## 附錄：已知的接點缺漏（依 B 分支 `38526d2`）

1. D-05（共同）仍 ⏳：`output/expansions/`、`output/cache/llm/` 尚無交接管道，J2 的 LLM 欄沒有真資料（Rocchio 可在本機用 `qe rocchio` 重產）。
2. 主表擴展檔檔名未寫入 config（目前為 `rocchio__d10_t20`、`llm__gemini-3.5-flash-lite__v1`）；LLM 檔的 variant 含 `__`，與 `{method}__{variant}` 的切分方式不一致。
3. prompt 路徑寫死在 CLI 預設值（`src/prompts/v1_qe_expand.txt`），config 中沒有對應的鍵；demo 的即時 LLM 需要此路徑。
4. `config.toml` 新增 `[llm]` 區段，但 CONTRACTS §1 的區段清單與 §11 範例未更新（仍為 `llm__MODEL_ID__v1.jsonl`、λ「示意值」）。
5. `pyproject.toml` 的 `llm` 分組註解仍寫「待 D-17 選定供應商」。
6. `expand_query_live_for_demo` 一律不讀 demo 快取（`use_cache=False`），同一自由 query 每次都會呼叫 API；demo 以 `session_state` 避免重複呼叫。
7. 即時介面沒有統一的例外型別（provider 例外、缺 key 的 `RuntimeError` 直接上拋）；demo 一律捕捉 `Exception`。
8. T05-08 的測試只涵蓋成功路徑，沒有驗證「呼叫失敗時 `llm_demo/` 不新增檔案」。
9. D-36：`evaluate.evaluate_run` 交給 ranx 前未依 `api.sort_key` 排序，demo 必做的 nDCG@10 可能與畫面名次不一致。
10. B 分支落後 main 11 個 commit；`pyproject.toml` 的 `llm`／`web` 分組相鄰，合併時可能衝突。
