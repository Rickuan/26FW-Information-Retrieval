# T02 排序引擎（成員 A）

> 任務與 DoD 見 [TASKS_A](../docs/TASKS_A.md)；介面見 [API.md](../docs/API.md)；公式與固定參數見 [CONTRACTS §6](../docs/CONTRACTS.md#6-排序模型定義)、D-11～D-13（不調整）；Pyserini 比對指標見 [CONTRACTS §9-2](../docs/CONTRACTS.md#9-技術注意事項)。
> 程式：`analyze.py`（T02-01）、`index.py`（T02-02）、`rank.py`（T02-03～05）、`verify.py`（T02-06、07）、`runs.py`（`run` 子命令）、`api.py`（接上正式版）；測試為同目錄的 `*.test.py`。
> 決策已定案（2026-12-15）：D-10（analyze 規則）、D-14／D-32（依賴與 Java）、D-15（門檻）、D-33（`open_engine("index")`），內容見 [DECISIONS](../docs/DECISIONS.md)。
> 正式引擎以 `EngineContract` 子類別驗收；尚未實作的 model／explain 在子類別以 `@unittest.skip("T02-0x")` 覆寫，`RankContractTest` 的 skip **最遲 T02-05 全部移除**（`IndexContractTest` 只繼承文件與統計部分的 `IndexContract`，沒有 skip）；不修改 `testing.py` 的斷言。

## 0. 真實資料統計（analyze 設計依據）

WANDS 的 name／description／features 已是 PTB 式斷詞（小寫、`` `` … '' `` 成對引號）；category 保留原大小寫與 `"`。表中為「數字後／其他位置」次數（scratch 腳本，未進版控）。

| 符號 | 主要出處（數字後／其他） | 數字後實例 | 其他位置實例 |
|---|---|---|---|
| `''` | name 13,008／41；desc 6,520／733；features 7,996／65；query 0 | `65.5 '' h x 40 '' w` | `` `` zen '' `` 閉引號 |
| `"` | category 422／0；query 3／0 | `Counter (24"-27")`、`fawkes 36" blue vanity` | — |
| `'`（排除 `'s`） | category 734／17；features 7,489／1,504；desc 344／11,077；**query 0** | `5' x 8' Area Rugs`、`rugsize : runner 2 ' 6 '' x 12'` | `Kids'`、所有格 |
| `” ″` ／ `’ ′` | desc 697／570 ／ 70／5,650 | `31.25 ” l`、`8 ’ wide`、`66 ’ ’ high` | 彎引號、所有格 |
| inch／inches | desc 284＋708；features 46＋942；category `90 Inch Curtains` 204；query 7 | `48 inch bathroom vanity` | `3-inch frame`（連字號後） |
| `in`／`in.` | name 386、desc 470、features 201；query 2 | `48 in entry table`、`36 in . x 15 in .` | 數字後下一個 token：`.` 717、`x` 47、**數字 42（`3 in 1`）** |
| ft／feet／foot | name 690／193、features 9／1,326、desc 198／2,080；**query 0** | `12 ft. w x 10 ft. d` | `cu . ft.`、`adjustable feet` |
| 黏在數字上 | `NxM` 396（空格版 1,216）；`<數字><單位>`：mm 199、in 118、ft 52、qt 33、inch 33 | query：`18x18`、`5x6`、`7qt` | 型號 `w003096809`、`e12` |
| 重音 | 6,621 篇含 `décor`；query 寫 `decor`（15 個） | — | — |

結論：`''`／`"`／`”` 在數字後幾乎都是英寸；`'` 在數字後是英尺（地毯尺寸）。query 沒有英尺寫法，英尺規則對評估幾乎沒有影響，但成本低，demo 使用者也會輸入 `5' x 8' rug`。以下規則全部採用（D-10）。

## 1. T02-01 `analyze()`（D-10）

- **流程**（全程不跨越 `\n`，單位規則只吃 `[ \t]`，保證 `analyze(contents)` = 五個欄位相加，契約測試 `test_contents_is_sum_of_fields`）：
  1. NFKD 去重音（`décor`→`decor`）；`⁄`→`/`；彎引號 `’‘′`→`'`、`”“″`→`"`。轉小寫。
  2. **英寸**：`<數字>` 後的 `''`、`"`、`' '`、`inch`、`inches`、`in.`、`in`（`in` 後面接數字時除外，排除 `3 in 1`）→ `inch`。
  3. **英尺**：`<數字>` 後的 `'`（不含 `'s`）、`ft`、`ft.`、`feet`、`foot` → `foot`。`9'10 ''` → `9 foot 10 inch`。
  4. **黏著拆開**：`18x18` → `18 x 18`；`<數字><單位>`（單位白名單：qt、pc、pcs、cm、mm、lb、lbs、oz、v、w、h、d、l、m、k、mah、gal）→ 拆開；其他字母數字混合（型號）不拆。
  5. **token**：小數 `72.5`、分數 `3/4` 各為一個 token；其餘取連續字母數字；連字號、`/`、`|`、`:`、引號、`'s` 一律當分隔（`mid-century`→`mid century`、`beige/black`→`beige black`）。features 的黏合屬性名（`rugsize`）不再切分。
  6. 去停用詞（nltk english，比對未 stem 的小寫 token；`in` 在步驟 2 已先轉換）→ Porter（nltk `PorterStemmer()` 預設模式，`lru_cache` 加速；`[analyze] stemming = false` 時略過）。
- **原型實測**：`fawkes 36" blue vanity` → `fawk 36 inch blue vaniti`；`48 in entry table …` → `48 inch entri tabl …`；`carpet 5x6` → `carpet 5 x 6`。
- **config**（T02-01 新增至 `[analyze]` 與 `config.py` SCHEMA）：`stemming = true`、`stopwords = "nltk-english" | "none"`、`units = true`。
- **`analyzer_ver`** = sha1（`[analyze]` 區段 + 程式內 `RULES_VERSION` + 實際停用詞清單排序後內容 + nltk 版本）前 12 碼。改規則必須遞增 `RULES_VERSION`，否則 hash 不會變。
- **停用詞資料不存在**：第一次呼叫時載入；`LookupError` → 呼叫 `nltk.download("stopwords", quiet=True)`（與 HW1、CI 相同）→ 仍失敗（離線）→ raise `RuntimeError`，訊息附上 `uv run python -m nltk.downloader stopwords`。**不退回空清單**，避免靜默改變斷詞結果。
- **api 接線**：`api.analyze`／`api.analyzer_ver` 改為委派 `qe_ir.analyze`（設定取自 config）；stub 透過 `api.analyze` 斷詞，自動跟著換；改寫 `stub.test.py` 的委派測試（該測試已註明 T02-01 會改寫）。
- **實作與計畫的差異**：(1) 單位詞 `feet`、`ft`、`inches` 不論前面有沒有數字都轉成 `foot`／`inch`（Porter 不會把 feet 變成 foot），`RULES_VERSION` = 2；(2) `d`、`m` 是 nltk 停用詞，不列入拆開清單（`5m` 保持一個 token）；單位清單也納入 hash；(3) Porter 不冪等（WANDS 約 2% 詞彙），新增規則「`analyze()` 只接受原始文字」，見 API.md；fixture 檢查改為「詞來自 analyze(原始文字)／在 fixture 詞彙表中」，Rocchio／RM3 假擴展只保留詞彙表中的詞。
- **DoD 驗證**：`analyze.test.py` 為每條規則與上表實例寫一個案例（含反例 `3 in 1`、`home 's`、`cu . ft.`、型號不拆、跨 `\n` 不合併）；hash：相同設定相同，改 `stemming`／`stopwords`／`RULES_VERSION` 皆不同；以注入的載入器模擬 `LookupError` 與離線失敗；`EngineContract` 在 stub 上仍全部通過。

## 2. T02-02 索引

- **儲存格式**：`output/indexes/{ds}/{analyzer_ver}/`
  - `meta.json`：格式版本、`analyzer_ver` 與設定、欄位清單、N、corpus 路徑與 sha256、建構時間、詞彙量。不存 k1、b、欄位權重（在載入時套用，k1/b 敏感度 T04-08 不需要重建索引）。
  - `docids.json`（內部編號 → docid 字串，依 corpus 順序）、`vocab.json`（排序後的詞彙表）。
  - 每個欄位（五欄 + contents）一個 `{field}.npz`：inverted CSR（`term_ptr`、`post_doc`、`post_tf`）、forward CSR（`doc_ptr`、`fwd_term`、`fwd_tf`）、`doc_len`。以 `allow_pickle=False` 載入，不用 pickle。
- **`doc_vector`**：讀 forward CSR；**`collection_stats`**：df、cf、total_terms、avg_len 在 build 時算好；欄位空白的文件也算進 N（同 stub）。
- **子命令**：`index build [--corpus …]`、`index info`。測試與 fixture 在記憶體中建索引，不寫入 `output/`。
- **預估**（原型實測，單一行程）：analyze 約 25 s、倒排約 10 s，轉 numpy 加存檔總計約 **1 分鐘**；建索引 RSS 峰值約 **1.2–1.5 GB**；42,994 篇、660 萬 token、詞彙約 5.8 萬；磁碟約 80 MB（未壓縮）；載入約 1–2 s、常駐約 300–500 MB。
- **實測（WANDS，`a2-e6fa669f1b33`）**：建索引含存檔 15.6 s、RSS 峰值 737 MiB、磁碟 163 MiB（未壓縮 npz；contents 4.84M postings，forward 與 inverted 各存一份 int32，比預估大一倍，`output/` 不進版控所以不壓縮）、詞彙 58,387；載入 0.33 s；42,994 篇的 contents 向量全部等於 `analyze(contents)`。
- **DoD 驗證**：fixture 上每個欄位的 df、cf、`doc_vector`、`collection_stats` 與 stub 完全相等；save → load round-trip 後全部相等；`meta.json` 記錄 `analyzer_ver`；`EngineContract` 子類別中 doc_vector／collection_stats 的測試通過（search／explain 暫時 skip）。

## 3. T02-03 BM25 + `search()` + baseline run

- **計分**：載入時為每個 model 算一次「impact 陣列」（與 contents postings 對齊，`impact = term_score(t, d)`），查詢時 `scores[post_doc] += w_t · impact`（numpy，N 維向量）。四個 model 共用這條路徑，所以 T02-04 只需要新增 impact 函式。
- **排序**：取分數 > 0 的文件，先用 numpy 找出 k 筆附近的候選（含所有與第 k 名同分的文件），再交給 `api.rank`，保證同分規則與 stub、run 檔完全一致。
- **`run` 子命令**（`runs.py`）：`run --model bm25 [--variant base]` → `output/runs/wands__bm25__none__base.trec` + `.meta.json`（`runs.build_meta`，depth 取自 `[output]`）。
- **`api.open_engine("index", corpus_path=None, cfg=None)`**：`corpus_path` 為 None 時載入 `[index] dir/{ds}/{analyzer_ver}/`（不存在 → 錯誤訊息提示 `index build`）；有給 → 在記憶體中建索引（測試、fixture demo）。這是 API.md 的新增項目（D-33）。
- **預估**：原型以純 Python dict 跑 480 個 query 要 64 s（p50 114 ms、p95 386 ms）；numpy 版本預估 **< 10 s**（含 analyze），QE 的長 query（30–50 詞）每個 < 50 ms。實測值於 T04-04 記錄。
- **DoD 驗證**：`rank.test.py` 在 fixture 上逐 query 比對 BM25 與 stub（≤ 1e-6）、決定性、k 截斷；WANDS 上產出 run 並以 `runs.read_run` 驗證格式。idf 已於 D-13 定案，不需要另記。
- **實測結果（`a2-e6fa669f1b33`）**：載入 0.79 s、BM25 impact 0.13 s；480 個 query 共 0.39 s、p50 0.79 ms、p95 1.09 ms、max 18 ms（原型純 Python 為 64 s）。ranx 粗算 nDCG@10 0.709、Recall@100 0.380、MAP 0.574；query 383（`minnestrista`）沒有任何命中。
- **與計畫的差異**：`search_text` 提前在 T02-03 實作（`run` 子命令需要），契約測試仍於 T02-04 起驗收；numpy 應在 T02-02 宣告，補於本 task（D-32）。

## 4. T02-06 Pyserini 驗證

- **做法**：JsonCollection 每篇 `{"id", "contents"}`，contents 由 `doc_vector` 展開（每個詞重複 tf 次，等同 `analyze(contents)` 的 bag-of-words；BM25 不使用位置）→ `pyserini.index.lucene --pretokenized` → BM25(1.2, 0.75)，query 為 `analyze()` 後的空白分隔字串（重複詞保留，等同 tf 權重），取 1000 筆。索引放在 `output/indexes/{ds}/{analyzer_ver}/pyserini/`；Pyserini run 寫在 `output/eval/verify/`，不混進 `output/runs/`，它是驗證用的中介產物，**不適用全域 DoD 的 run meta 規則**。
- **同分處理**：WANDS 同分文件很多。計算重疊率與 τ 之前，兩邊的 1000 筆結果都先以 `api.sort_key` 重新排序（分數四捨五入到 6 位後降冪、同分 docid 字串升冪；Pyserini 的 float32 分數同樣處理），再截取 top-10／top-100；Kendall τ-b 以兩邊的分數計算，任一邊同分的文件對不算一致也不算不一致。另記錄各 query 的同分比例，供解釋差異。
- **比對**（`verify` 子命令）：逐 query 計算 top-10／top-100 重疊率（|A∩B| / max(|A|,|B|)）、Kendall τ-b（top-100 交集，純 Python 實作）、ΔnDCG@10（ranx）；寫入 `pyserini_compare.csv`（`query_set` = fixture／wands；各指標的平均值、最小值）。不加「未達門檻的 query 數」：逐 query 明細已在 `pyserini_per_query__{fixture,wands}.json`。
- **預期差異來源**：Lucene 文件長度以 1 byte 有損編碼（SmallFloat）、Lucene BM25 分子省略 (k1+1)（只改尺度）、float32 分數、同分以內部 docid 排序。選配診斷：把本引擎的長度換成 Lucene 量化後的值重算，若差異歸零即可確認來源。
- **環境**：**JDK 21**（Pyserini ≥ 0.38／Anserini ≥ 0.36 的需求；安裝前以鎖定版本的 README 再確認），由使用者自行安裝；`env` 子命令已會檢查。Pyserini 只在本機安裝（`uv sync --group verify`）。
- **備案**：Pyserini 安裝困難（例如 py3.12 無法解析依賴）時，改為以 `subprocess` 直接呼叫 Anserini fat jar（`java -cp … IndexCollection -pretokenized`、`SearchCollection -bm25 -bm25.k1 1.2 -bm25.b 0.75`），比對流程不變；改用時記入 D-14。
- **CI 跳過**：CI 只執行 `uv sync --locked`（只裝 dev 分組）。`verify.test.py` 中，純 Python 的比對函式一律測試；需要 Pyserini 的案例加 `@unittest.skipUnless(find_spec("pyserini") and shutil.which("java"), …)`（用 `find_spec` 判斷，不 import，避免觸發 jnius）。
- **D-15 門檻**（WANDS 480 query 的平均值）：top-10 重疊 ≥ 0.90、top-100 重疊 ≥ 0.90、Kendall τ ≥ 0.80、|ΔnDCG@10| ≤ 0.01。fixture 上預期名次完全相同（同分除外）。
- **未達門檻**：`verify` 只標示「達到／未達」，不當成失敗（exit code 0）；依 AGENTS 停下調查（先排除 `analyze()` 不一致與實作錯誤），回報結果；報告寫明差異來源。
- **與計畫的差異**：Pyserini API 的分數四捨五入到 4 位並以 1e-6 錯開同分，同分資訊會消失，所以比對改用同一 Pyserini 索引上 Lucene `BM25Similarity` 的原始分數（× (k1+1)），並檢查 Pyserini API 的名次與它一致；門檻值放在 config `[verify]`。
- **結果**：WANDS 四項皆達 D-15（top-10 0.955、top-100 0.980、τ 0.943、ΔnDCG@10 +0.0005）；代入 Lucene 編碼長度後三項皆為 1.000（DECISIONS D-15 2026-12-15）。
- **DoD 驗證**：fixture 上可建索引並查詢（有 Java 的機器）；WANDS 上的結果與差異來源寫入 DECISIONS，明確寫出是否達到門檻；未達 → 依 AGENTS 停下回報。

## 5. T02-07 Baseline 健全性檢查

- **內容**（`verify sanity`，輸出 `output/eval/verify/sanity.csv`）：run 格式與覆蓋率（沒有結果的 query、不足 1000 筆的 query）；以 ranx 計算 nDCG@10、Recall@100、MAP，judged@10 自行計算；和 Pyserini run 的相同指標並列；評估流程自我檢查：oracle run（依 qrels grade 排序）的 nDCG@10 必須為 1（query 366 除外）、隨機 run 為下限；列出與 Pyserini 的 nDCG@10 相差 > 0.1 的 query 供人工檢查。
- **異常即停**：oracle ≠ 1、我方指標低於隨機 run、或違反 D-15 → 停下查資料處理與評估，不進 QE。
- **DoD 驗證**：腳本在 fixture 上跑通（Pyserini 部分無 Java 時 skip）；WANDS 結論寫入 DECISIONS。
- **結果**：0 個 FAIL；nDCG@10 0.7092（Pyserini 0.7086）、oracle 皆為 1、隨機 0.0062；逐 query 相差 > 0.1 只有 query 424（長度編碼）。結論記為 D-34。逐 query 列表門檻放在 config `[verify] ndcg10_query_diff`。

## 6. T02-04 VSM、BM25F-a、BM25F-b

- **impact 函式**：VSM 依 D-13（文件 ltc，‖d‖ 在載入時由 forward contents 算出）；BM25F-a 以各欄位 postings 對齊到 contents postings 後算 tf̃，再飽和；BM25F-b 為各欄位 BM25 加權和。邊界情況（空欄位、avglen = 0）照 stub 處理。
- **附帶 run**：`wands__vsm__none__base`、`wands__bm25f_a__none__w32211`、`wands__bm25f_b__none__w32211`（T04-01 主表需要）。
- **DoD 驗證**：移除 search 系列的 skip；`EngineContract` 的 `test_search_matches_reference` 等在四個 model 上全部通過（≤ 1e-6）；VSM 權重方案已記入 DECISIONS（D-13），不另記。
- **結果**：fixture 上與 stub 的最大誤差 vsm 2.2e-16、bm25f_a 4.4e-16、bm25f_b 3.6e-15，名次完全相同；WANDS 三個 run 各 0.37～0.39 s（p95 ≈ 1.1 ms）；ranx 粗算 nDCG@10：vsm 0.571、bm25 0.709、bm25f_a 0.739、bm25f_b 0.757。

## 7. T02-05 `search_text()` + `explain()`

- **`search_text`**：`search(Counter(analyze(text)))`。**`explain`**：以純 Python 依同一組公式逐 (詞, 欄位) 計算，不走 impact 陣列；BM25F-a 依各欄位對 tf̃ 的貢獻按比例分配（同 stub、API.md）。
- **收尾**：移除所有 skip；`api.open_engine` 預設仍是 `"stub"`；更新 API.md（`"index"` 用法、analyze 規則摘要、範例輸出）。
- **DoD 驗證**：正式引擎通過 `EngineContract` 全部測試（含 explain 加總 ≤ 1e-9）。
- **結果**：`RankContractTest` 沒有任何 skip；explain 與 stub 逐項一致；加總與 search 的最大差異 fixture ≤ 3.6e-15、WANDS（480 query × 4 model × top-10）≤ 2.8e-14；每次 explain 0.06～0.18 ms。

## 8. 新增依賴

| 套件 | 分組 | 理由 |
|---|---|---|
| numpy | core | 索引 CSR 與向量化計分；目前已透過 pandas 間接安裝，改為明確宣告 |
| pyserini | verify | 只用於 T02-06，只在本機安裝；附帶 pyjnius、torch、transformers、faiss 等（數 GB），所以不放進 CI 會安裝的分組；裝不起來改用 Anserini jar（§4 備案） |
| ranx | dev | T02-07、T04-01 替代品、B 的 T06-02 參考值（pyproject 已註明）；CI 會安裝（含 numba），需告知 B |

## 9. `analyzer_ver` 改變時要重建的產物

| 產物 | 處理 |
|---|---|
| `output/indexes/{ds}/{ver}/`（含 pyserini/） | 新目錄，`index build` 重建 |
| WANDS 上所有 run（A、B） | 重跑；meta 的 `analyzer_ver` 用來偵測 |
| B 的真實 expansion | Rocchio／RM3 重新產生；LLM 從快取重跑後處理（不呼叫 API） |
| `fixtures/expansions/*.jsonl` | `testing.regenerate_fixture_expansions(write=True)`：orig、LLM 由原始文字 analyze 一次；Rocchio／RM3 只保留 fixture 詞彙表中的詞（不重複 analyze）；測試檢查檔案 = 重產結果 |
| `docs/API.md` 範例、`data stats` CSV | 更新／重跑 |
| 不需要重建 | `fixtures/runs/*`（合成的評估輸入，B 的 ranx 參考值依賴它）、`fixtures/hand/*`（以 `str.split` 斷詞） |


## 10. 進度

- [x] T02-01 `analyze()`：規則與測試、api／config 接線、假 expansion 重產、API.md、`data stats` 重跑
- [x] T02-02 索引：`Index` build／save／load、`index` 子命令、WANDS 建索引實測
- [x] T02-03 BM25：`RankEngine`、`open_engine("index")`（API.md）、`run` 子命令、baseline run 與實測
- [x] T02-06 Pyserini：`verify pyserini`、Lucene 原始分數比對與長度診斷、結果記入 D-15
- [x] T02-07 健全性檢查：`verify sanity`、meta 缺索引位置的錯誤訊息、結論記為 D-34
- [x] T02-04 VSM、BM25F-a、BM25F-b：三個 impact 函式、移除 search 系列 skip、三個 WANDS run
- [x] T02-05 `explain()`：逐 (詞, 欄位) 拆解、移除所有 skip、API.md 收尾
