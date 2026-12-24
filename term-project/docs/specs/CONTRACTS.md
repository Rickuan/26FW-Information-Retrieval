# 契約（成員 A、成員 B 都必須嚴格遵守）

> **變更規則**：本檔任何內容的變更都必須經兩位成員同意，並**先改本檔、再改程式**。本檔是以下事實的唯一出處；其他文件只以連結引用。

## 1. 目錄結構

以 HW3 為範本：程式全部放在 `src/`；`src/main.py` 是唯一入口；模組放在套件 `src/qe_ir/` 之下，依功能分成七個子套件（`core/`、`data/`、`engine/`、`experiments/`、`expansion/`、`evaluation/`、`demo/`；D-46），`qe_ir/` 與各子套件的 `__init__.py` 只有 docstring、不 re-export，一律以完整路徑匯入（`from qe_ir.core import config`）；不另設 `scripts/`、`notebooks/`、`tests/`，也不使用 Makefile。

```
term-project/
├── AGENTS.md  .BLUEPRINT.term-project.md  README.md
├── pyproject.toml  uv.lock          # 只列依賴（分組：core / verify / llm / web / dev）；不做套件安裝
├── config.toml                      # 共用設定（進版控）：[data] [analyze] [index] [rank] [qe] [eval] [demo] [paths] 與實驗網格 [[experiments]]
├── config.local.toml.example        # 本機覆寫範例；複製成 config.local.toml（不進版控）放 API key 與本機路徑
├── fixtures/                        # §7 的 fixture 資料（含 README.md：資料說明與極小手算案例）
├── plans/                           # 依根目錄 AGENTS.md §2
├── dataset/                         # WANDS 原始資料，手動下載（DATA.md）；整個目錄 gitignored
│   ├── raw/                         # product.csv query.csv label.csv
│   └── LICENSE  read_dataset.ipynb
├── output/                          # 一切衍生產物；預設 gitignored（例外待 D-05，見 §1.1）
│   ├── processed/wands/             # corpus.jsonl queries.tsv qrels.tsv
│   ├── data/                        # data_stats.csv（data stats）、schema_inspect.md（data inspect）
│   ├── indexes/
│   ├── expansions/                  # 評估用擴展檔
│   ├── cache/llm/                   # 正式 LLM 快取（評估只讀這裡）
│   ├── cache/llm_demo/              # demo 即時呼叫的快取；一律不進版控，評估禁止讀取
│   ├── runs/                        # *.trec + *.meta.json
│   └── eval/                        # metrics.csv per_query.csv query_features.csv efficiency.csv figures/ tables/ verify/
├── src/
│   ├── main.py                      # 唯一入口：uv run python src/main.py <子命令>
│   ├── qe_ir/                       # 套件根（只有 __init__.py）；測試檔 [filename].test.py 與模組同目錄
│   │   ├── core/                    # config env api testing：設定、環境、§5 介面、測試 helper
│   │   ├── data/                    # wands：WANDS 原始資料 → corpus／queries／qrels
│   │   ├── engine/                  # analyze index rank stub：文字處理、索引、排序模型、stub 引擎
│   │   ├── experiments/             # runs verify rank_experiments rank_summary reproduce
│   │   ├── expansion/               # llm prf qe：查詢擴展
│   │   ├── evaluation/              # evaluate analysis plots：評估、分析、圖表
│   │   └── demo/                    # web qe_adapter：Web demo
│   ├── prompts/                     # v1_*.txt（含版本 id）
│   └── templates/                   # Web demo 模板（僅在 D-29 選定的框架需要時建立）
└── docs/                            # 本組文件 + OVERVIEW.md、specs/（API.md 等）、reports/（data_report.md experiments.md qe_sample_review.md）
```

**`src/` 檔案與負責人**（每個檔案只有一位負責人，**兩人不修改同一個檔案**；需要對方檔案的功能時，透過其公開函式或向負責人提 issue）：

| 檔案 | 負責人 | 內容 | 對應 task |
|---|---|---|---|
| `src/main.py` | A | 子命令註冊表（見 §1.3）；B 的子命令由 B 以 PR 新增註冊列 | T00-01 |
| `src/qe_ir/core/config.py` | A | 讀取 `config.toml`，若 `config.local.toml` 存在則逐鍵覆寫（比照 HW3 `rag/config.py`）；路徑以 `term-project/` 為基準解析 | T00-01 |
| `src/qe_ir/core/env.py` | A | `env` 子命令：環境檢查（Python、RAM、磁碟；verify 分組下檢查 Java 與 pyserini） | T00-01 |
| `src/qe_ir/core/api.py` | A | §5 介面的唯一入口 | T00-03、T02-05 |
| `src/qe_ir/core/testing.py` | A | 測試 helper；提供 `fixtures/` 路徑 | T00-02 |
| `src/qe_ir/data/wands.py` | A | `data` 子命令：schema 探查、corpus／queries／qrels writer、驗證器、資料統計圖（原始資料手動下載，見 DATA.md） | T01-01～T01-04 |
| `src/qe_ir/engine/analyze.py` | A | `analyze()` 與 `analyzer_ver` | T02-01 |
| `src/qe_ir/engine/index.py` | A | 分欄位與串接 inverted index、forward index、collection 統計、序列化 | T02-02 |
| `src/qe_ir/engine/rank.py` | A | VSM、BM25、BM25F-a、BM25F-b、`search`、`search_text`、`explain` | T02-03～T02-05 |
| `src/qe_ir/engine/stub.py` | A | fixture 上的暴力法 stub 引擎；直接照 §6 公式以迴圈計算，作為 VSM、BM25、BM25F-a、BM25F-b 的參考實作 | T00-03 |
| `src/qe_ir/experiments/runs.py` | A | TREC run 讀寫、run meta、實驗登錄表、實驗網格執行器 | T00-04、T04-02、T04-03 |
| `src/qe_ir/experiments/verify.py` | A | Pyserini 索引與比對、baseline 健全性檢查 | T02-06、T02-07 |
| `src/qe_ir/experiments/rank_experiments.py` | A | 模型比較主表、效率、欄位／stemming 消融、5-fold CV、k1/b 敏感度 | T04-01、T04-04～T04-08 |
| `src/qe_ir/experiments/rank_summary.py` | A | `rank-report summary`：彙整排序實驗（模型比較、欄位消融、k1 掃描、效率）成一份摘要，只讀已產生的結果 | T04（`rank-report summary`） |
| `src/qe_ir/experiments/reproduce.py` | A | `reproduce` 子命令：只呼叫各模組的公開函式串成完整流程 | T08-02 |
| `src/qe_ir/expansion/llm.py` | B | LLM client、正式快取、批次生成、後處理、demo 用不走快取的介面 | T05-01～T05-03、T05-08、T05-13 |
| `src/qe_ir/expansion/prf.py` | B | Rocchio、RM3 | T05-05、T05-06 |
| `src/qe_ir/expansion/qe.py` | B | composer、各 QE 方法的 runner、QE 相關敏感度與疊加實驗 | T05-04、T05-07、T05-09～T05-15 |
| `src/qe_ir/evaluation/evaluate.py` | B | 評估指標、judged@k、顯著性、結果彙整、condensed-list、bootstrap | T06-02～T06-06 |
| `src/qe_ir/evaluation/analysis.py` | B | per-query Δ、query 特徵、分組、案例研究、擴展詞命中率、oracle、選擇性擴展 | T07-01～T07-03、T07-05～T07-07 |
| `src/qe_ir/evaluation/plots.py` | B | `figures` 子命令：分析圖表 | T07-01、T07-04 |
| `src/qe_ir/demo/web.py` | A | Web demo | T03-01～T03-06 |
| `src/qe_ir/demo/qe_adapter.py` | A | Web demo 的 QE 轉接層（Rocchio／RM3／LLM 欄的擴展來源、demo 快取；`FakeB`／`RealB` 切換） | T03-01 |

非程式檔的負責人：`fixtures/` 由 A 建立，B 只新增自己的評估參考值檔（ranx 產生，T06-02）與假 expansion／run 檔；`src/prompts/` 歸 B；`src/templates/` 歸 A；`config.toml` 的各區段由使用該區段的模組負責人維護（`[eval]` 歸 B，T06-01；`[[experiments]]` 歸 A）；`config.local.toml` 由各成員自行維護、不進版控。

### 1.1 交接產物的版控

> 狀態：⏳ 待共同確認（D-05）。

成員 B 產生的 `output/expansions/` 與 `output/cache/llm/` 是成員 A 的 demo 與重現流程（`reproduce` 子命令）的輸入。若一律 gitignore，兩人之間沒有交接管道，重現流程也會斷線。

**大小估計**（480 個 query；假設待 D-19～D-21 定值後修正）：

| 項目 | 假設 | 估計 |
|---|---|---|
| Rocchio／RM3 擴展檔（每份） | `orig` 2–5 詞；`expansion` 截斷為數十詞；每個詞條約 20–30 bytes；meta 約 0.3 KB | 480 × 約 1.5 KB ≈ 0.7 MB |
| LLM 擴展檔（每份） | 同上，另含 `raw` 約 1–2 KB | 480 × 約 3 KB ≈ 1.5 MB |
| 正式 LLM 快取（每個 model × prompt 版本） | 每次呼叫一個 json（prompt + 回應 + meta）約 3–5 KB | 480 × 約 4 KB ≈ 2 MB |
| 必做合計 | 三份擴展檔 + 一組快取 | 約 4–5 MB |
| 加分合計 | 敏感度每個參數組合多一份擴展檔；prompt 變體多兩組快取與擴展檔 | 再加約 10–20 MB |

單檔遠低於 GitHub 的單檔警告門檻（50 MB）。

**提案**：
- (a) **建議**：`output/expansions/` 與 `output/cache/llm/` 進版控，其餘 `output/` 仍 ignore；權重以 6 位小數寫出、dict 依 key 排序，以縮小 diff；快取檔不得含 API key。**注意**：此作法與根目錄 `AGENTS.md` §7.2（所有 `output/` 必須 ignore）衝突，採用時須由團隊確認此例外。
- (b) 備案：依根目錄 `AGENTS.md` §7.3，以 GitHub Release 附件交付這兩個目錄的壓縮檔，`reproduce` 子命令從附件取得。

`output/cache/llm_demo/` 不論採哪個方案都**一律不進版控**。D-05 決定前，所有 `output/` 一律 ignore；成員 A 以 §7 的假檔開發，不受影響。

### 1.2 測試規則

- 測試框架：`unittest`；不使用 pytest，不使用 `conftest.py`。
- 測試檔與被測模組放在同一目錄，命名 `[filename].test.py`（例：`src/qe_ir/engine/rank.test.py`），結尾為 `if __name__ == "__main__": unittest.main()`。
- 每個測試檔可在 `term-project/` 下以 `uv run python <path>` 逐檔執行（與 repo CI 一致）。
- 不做可編輯安裝。比照 HW3，測試檔在任何 `qe_ir` import 之前加入一行 `sys.path.insert(0, str(Path(__file__).resolve().parents[2]))`（測試檔位於 `src/qe_ir/<子套件>/`），把 `src/` 放到匯入路徑最前面，再以 `from qe_ir.<子套件>.<模組> import ...` 或 `from qe_ir.<子套件> import <模組>` 匯入，避免同一模組以兩個名稱被載入兩份。`src/main.py` 直接執行時 `src/` 已在匯入路徑上，不需要這一行。
- 全部測試：`for t in src/*.test.py src/qe_ir/*/*.test.py; do uv run python "$t" || break; done`（CI 以 `rglob("*.test.py")` 找出全部測試檔）。
- 共用 helper 放在 `qe_ir.core.testing`（`src/qe_ir/core/testing.py`），並由它提供 fixture 資料路徑；fixture 資料放在 `term-project/fixtures/`，路徑取自 `config.toml` 的 `[paths] fixtures_dir`，以 `term-project/` 為基準解析（比照 HW3），與目前工作目錄無關。

### 1.3 子命令

所有操作一律以 `uv run python src/main.py <子命令>` 執行（在 `term-project/` 下）；`uv run python src/main.py --help` 列出全部子命令。比照 HW3 的 `src/main.py`：`main.py` 只維護「子命令 → 模組」的註冊表（模組欄為 `src/qe_ir/` 之下的路徑；註冊表中寫成 `qe_ir.<子套件>.<模組>`），只匯入被選中的模組；每個子命令模組實作 `HELP: str`、`add_arguments(parser)`、`run(args) -> int` 三項。

| 子命令 | 模組 | 負責人 |
|---|---|---|
| `env` | `core/env.py` | A |
| `data`（inspect／build／validate／stats） | `data/wands.py` | A |
| `index` | `engine/index.py` | A |
| `run`（排序模型 run；`--grid` 讀 `config.toml` 的 `[[experiments]]`） | `experiments/runs.py` | A |
| `verify` | `experiments/verify.py` | A |
| `rank-report` | `experiments/rank_experiments.py`（`summary` 交給 `experiments/rank_summary.py`） | A |
| `demo` | `demo/web.py` | A |
| `reproduce` | `experiments/reproduce.py` | A（共同 task T08-02） |
| `qe`（llm-generate／rocchio／rm3／run；內部呼叫 `expansion/llm.py`、`expansion/prf.py`） | `expansion/qe.py` | B |
| `eval` | `evaluation/evaluate.py` | B |
| `analysis` | `evaluation/analysis.py` | B |
| `figures` | `evaluation/plots.py` | B |

子命令內的選項由各模組負責人自行定義，寫入 `docs/specs/API.md` 或模組 docstring。

## 2. 資料契約

| 產物 | 路徑 | 格式 | 產生者 → 使用者 |
|---|---|---|---|
| Corpus | `output/processed/{ds}/corpus.jsonl` | 每行 `{"id": str, "name": str, "class": str, "category": str, "description": str, "features": str, "contents": str}`；`id` 唯一；`category` 保留原始 `/` 分層字串；`contents` 為五個欄位依固定順序以換行串接；缺值以空字串表示 | T01-02（A）→ T02-02（A）、T02-06（A）、T03-01（A） |
| Queries | `output/processed/{ds}/queries.tsv` | `qid\tquery[\tquery_class]`，UTF-8，含 header | T01-03（A）→ 幾乎所有 |
| Qrels | `output/processed/{ds}/qrels.tsv` | TREC：`qid 0 docid grade`；grade 為整數，0 = 不相關；label→grade 映射讀自 `config.toml` 的 `[eval]` 區段（§10） | T01-03（A）→ T06（B） |
| 索引 | `output/indexes/{ds}/{analyzer_ver}/` | 內部格式由 A 決定；必須記錄 `analyzer_ver`、欄位清單與建構參數。**成員 B 只透過 §5 介面存取** | T02-02（A）→ `api.py` |
| Expansion | `output/expansions/{method}__{variant}.jsonl` | 見 §3 | T05-03、T05-05、T05-06（B）→ T05-04、T07-03、T07-05（B）、T03-01（A） |
| LLM 正式快取 | `output/cache/llm/*.json` | key = hash(model, prompt, params) | T05-01（B，內部） |
| LLM demo 快取 | `output/cache/llm_demo/*.json` | 同上；**評估流程禁止讀取，一律不進版控** | T05-08（B）→ T03-01（A） |
| Run | `output/runs/{run_name}.trec` | TREC：`qid Q0 docid rank score tag`，每個 query 最多 1000 筆（只輸出分數 > 0 的文件，可能少於 1000 筆或沒有任何列）；排序規則同 §5 | 所有排序／QE／選擇器 → 評估／分析 |
| Run meta | `output/runs/{run_name}.meta.json` | config 快照、git hash、seed、時間、輸入檔 hash、`analyzer_ver` | T00-04（A） |
| 指標 | `output/eval/metrics.csv` | `run_name,metric,value` | T06-04（B） |
| 逐 query 指標 | `output/eval/per_query.csv` | `run_name,qid,metric,value` | T06-02（B）→ T07（B）、T03-02（A）、T04（A） |
| Pyserini 驗證 | `output/eval/verify/pyserini_compare.csv` | `query_set,metric,value`（§9-2 的指標） | T02-06（A）→ T08-01 |
| 排序模型比較表 | `output/eval/tables/rank_models.csv`（另有同內容的 `rank_models.md` 供報告使用） | `run_name,metric,value,delta,raw_p,adj_p,is_sig`；`metric ∈ {ndcg@10, recall@100, map@{map_depth}, judged@10, ndcg@10_condensed}`；`delta` 為與 baseline（`wands__bm25__none__base`）之差；p 值只填 nDCG@10、Recall@100、MAP 的非 baseline 列（每個指標一個 Holm family），其餘留空；`is_sig` 為 `true`／`false`／空；由 `rank-report models` 重生（D-35） | T04-01（A）→ T08-03（共同） |
| 結果總表 | `output/eval/tables/results.csv`（另有同內容的 `results.md`，並寫一份進版控的 `docs/reports/results.md`） | `run_name,family,metric,value,delta,raw_p,adj_p,is_sig`；`family ∈ {baseline, model, qe}`；run 清單為 `[rank_report] model_runs` 與 `qe_runs`（QE run 的 meta 中 model 須為 bm25、λ 須等於 `[qe]` 的主表值）；`metric` 與 `delta` 同「排序模型比較表」；p 值只填 nDCG@10、Recall@100、MAP 的非 baseline 列，每個指標的排序模型與 QE 各為一個 Holm family（各 m = 3）；`is_sig` 為 `true`／`false`／空；由 `rank-report results` 重生（D-41） | T08-03（共同）→ T08-01 |
| 效率 | `output/eval/efficiency.csv` | `item,value,unit`（索引大小、建索引時間、query 延遲 p50/p95） | T04-04（A）→ T08-01 |

## 3. Expansion 格式與正規化規則

三種方法共用；每行一個 query：

```
{"qid": str | null,
 "query": str,
 "method": "rocchio" | "rm3" | "llm",
 "orig": {term: weight},          # analyze(query) 的 tf，正規化為總和 1
 "expansion": {term: weight},     # 擴展詞分布，見正規化規則
 "raw": str | null,               # LLM 原始輸出；Rocchio／RM3 為 null
 "meta": {"analyzer_ver": str, "params": {...}, "model": str?, "prompt_ver": str?,
          "feedback_model": str?, "ts": str}}
```

- 所有 term 皆為 `analyze()` 的輸出。`meta.analyzer_ver` 與目前 `analyze()` 設定的 hash 不一致時，該擴展檔**視為失效**，須重新產生（LLM 的 `raw` 在快取中，重跑後處理即可，不需重新呼叫 API）。
- **正規化**：`orig` 與 `expansion` 的權重皆為非負實數，且各自總和為 1；`expansion` 先依方法參數截斷（例如 top-N 詞），再正規化。負權重（例如 Rocchio 的負回饋項）一律截為 0 後才正規化。`expansion` 可以包含原 query 詞。
- **不存最終 query**：最終 query 由 composer（T05-04）依 config 的 λ 即時組合：`final = λ·orig + (1−λ)·expansion`（以詞為 key 相加）。方法原生公式中「原 query 權重」的角色（Rocchio 的 α/β 比例、RM3 的 original query weight）一律以各方法的 λ 表達：`λ_rocchio`、`λ_rm3`、`λ_llm`。因此 λ 敏感度分析不需要重新生成擴展檔。
- `qid` 允許為 null，**僅限 demo 自由輸入的 query**；評估用擴展檔的 `qid` 必須非 null（由 T01-04 的驗證器檢查）。

## 4. Run 命名規則

`{dataset}__{model}__{qe}__{variant}`，`model ∈ {vsm, bm25, bm25f_a, bm25f_b}`，`qe ∈ {none, rocchio, rm3, llm_v1, ...}`。
例：`wands__bm25__none__base`、`wands__bm25f_a__none__w32211`、`wands__bm25__rocchio__lam05`、`wands__bm25__llm_v1__lam05`。

## 5. 加權 query 介面

實作：成員 A；使用：成員 B 與 Web demo。**介面清單、簽名、回傳型別、屬性名稱與錯誤處理只寫在 [docs/specs/API.md](API.md)**，本節只規定原則。介面文件與 fixture 上可執行的 stub 引擎由 T00-03 最先交付。

1. **只能透過 API 存取索引**：成員 B 的 Rocchio、RM3、composer、評估與分析，以及 Web demo，只透過 [API.md](API.md) 的介面存取索引與 collection 統計，不得直接讀索引檔或自行掃描 corpus。
2. **`analyze` 是全系統唯一文字處理**：索引、Rocchio、RM3、LLM 擴展詞、UI 高亮都只能呼叫它。設定的 hash 即 `analyzer_ver`；設定變更 → 索引與所有擴展檔皆須重建。
3. **線性計分**：`score(d) = Σ_t w_t · term_score(t, d)`，`term_score` 見 §6；query 權重為非負數，尺度不影響排序（原始 tf 或正規化權重皆可）。
4. **排序規則**：依分數降冪，**同分時 docid 以字串升冪**；只回傳分數 > 0 的文件，最多 k 筆（同分的精度定義見 API.md）。run 檔沿用同一規則（§2）。
5. **可解釋**：分數拆解的各項加總必須等於檢索給出的分數。
6. **同一組契約測試**：stub 與真引擎必須通過同一組介面契約測試；介面變更依本檔開頭的變更規則，先改 API.md 與契約測試，再改程式。

## 6. 排序模型定義

以下參數於**任何實驗結果產生前固定**（決策見 DECISIONS 的 D-11、D-12、D-13）。

| model | term_score(t, d) | 備註 |
|---|---|---|
| `vsm` | 延續 HW2 的 TF-IDF 權重方案，文件端做長度正規化 | 參考用；權重方案由 T02-04 記入 DECISIONS |
| `bm25` | 在串接欄位 `contents` 上：`idf(t) · tf·(k1+1) / (tf + k1·(1 − b + b·len/avglen))` | **所有 QE 方法的 baseline** |
| `bm25f_a` | `tf̃ = Σ_f w_f · tf_f / (1 − b_f + b_f·len_f/avglen_f)`；`term_score = idf(t) · tf̃ / (k1 + tf̃)` | 真正的 BM25F：先加權合併 tf 再飽和 |
| `bm25f_b` | `Σ_f w_f · BM25_f(t, d)` | 各欄位 BM25 分數加權相加；每個欄位使用自己的長度統計 |

**固定值**：

- **k1 = 1.2、b = 0.75**（課本預設）；Pyserini 驗證使用同一組。
- **欄位權重 w_f：name 3、class 2、category 2、features 1、description 1**。
- **BM25F 各欄位的 b_f 一律等於 b**。
- idf 公式與 idf 的統計來源（整份文件或各欄位）由成員 A 於 T02-03 定案，記入 D-13。

## 7. Fixture 規格

`fixtures/` 提供最小資料集：10 篇分欄位文件、4 個 query、qrels，以及：

- **排序模型的參考答案**：以 T00-03 的 stub 引擎為準。stub 直接照 §6 公式以迴圈計算 VSM、BM25、BM25F-a、BM25F-b，不做任何最佳化。
- **極小手算案例**（成員 A，T00-02）：2～3 個（例如一篇文件、一個詞），使用 §6 的固定值，只用來驗證 stub 的公式寫對了；手算過程寫在 `fixtures/README.md`。
- **正式引擎的驗收**：在 fixture 上，每個 model 的分數都必須與 stub 一致（誤差 ≤ 1e-6）；BM25 另外在真實資料上與 Pyserini 比對（§9-2）；`explain()` 各項加總必須等於 `search` 分數。
- **評估指標的參考答案**（成員 B，T06-02）：nDCG@10、Recall、MAP 以 ranx 在 fixture 上算出的值為準，不必手算；ranx 沒有提供的指標（例如 judged@k）以極小手算案例驗證。
- **假檔案**：三種方法各一份假的 expansion jsonl、假的 run 檔、Mock LLM client 的固定回應。

所有模組都要能只靠 fixture 與 T00-03 的 stub 引擎完成開發與測試。fixture 路徑由 `qe_ir.core.testing` 提供（§1.2）。

## 8. A↔B 交接表與接合點

| 提供方 → 使用方 | 交付物 | 使用方在拿到之前的替代品 |
|---|---|---|
| A → B | 介面文件 + stub 引擎（T00-03） | 無；此項為 A 的**第一個交付物** |
| A → B | `analyze()`（T02-01） | ✅ 已可使用：正式版 `api.analyze`（`analyzer_ver` 改變時重跑後處理）；建置步驟見 [README 快速開始](../../README.md#快速開始) |
| A → B | `doc_vector`／`collection_stats`（T02-02） | ✅ 已可使用：真索引 `api.open_engine("index")`；建置步驟見 [README 快速開始](../../README.md#快速開始)（fixture 測試仍可用 stub 引擎） |
| A → B | corpus／queries／qrels（T01-02～T01-04） | ✅ 已可使用：`data build` 產生於 `output/processed/wands/`；步驟見 [README 快速開始](../../README.md#快速開始)（測試仍用 fixture） |
| A → B | 真索引上的 BM25 baseline run（T02-03） | ✅ 已可使用：`output/runs/wands__bm25__none__base.trec`；產生步驟見 [README 快速開始](../../README.md#快速開始) |
| A → B | 實驗網格執行器（T04-03）→ B 的敏感度分析 | 以 config 逐一執行 runner |
| B → A | 等級映射與二元門檻（T06-01） | `config.toml` 的 `[eval]` 區段預設值（§10） |
| B → A | 評估工具（T06-02） | A 直接用 ranx 或 pytrec_eval |
| B → A | 顯著性檢定（T06-03）→ T04-01 | A 先直接用 ranx 的檢定 |
| B → A | 結果彙整 `metrics.csv`（T06-04）→ T04-02 | fixture 上的假 `metrics.csv` |
| B → A | 三種方法的 expansion jsonl（T05-03、T05-05、T05-06） | fixture 的假 expansion jsonl；交接方式見 §1.1 |
| B → A | Rocchio 的 `expand(query)`（T05-05） | 回傳 `expansion = orig` 的 stub |
| B → A | 不走快取的 LLM 呼叫介面（T05-08） | Mock LLM client |
| B → A | `per_query.csv`（T06-02）→ T03-02 | ranx 算出的逐 query nDCG@10 |

| 接合點 | 內容 | 條件 | 負責 |
|---|---|---|---|
| J1（A 側完成） | QE 改跑真索引 | T02-02、T02-03、T02-07（A）通過；T05-05、T05-06、T05-07（B）在 stub 上通過 | B（A 協助） |
| J2 | UI 接上真的 QE | J1 完成；T03-01（A）、T05-08（B）通過 | A（B 協助） |
| J3 | 結果合成總表 | J1 完成；T06-04（B）、T04-01（A）產出 | 共同（T08-03） |

## 9. 技術注意事項

1. **單一文字處理**：規定見 §5 `analyze`；任何模組自行斷詞都會讓擴展詞與索引詞彙對不上。
2. **Pyserini 只比對，不求分數相同**：以 pretokenized 模式建索引（輸入為 `analyze()` 的輸出），比對 top-10／top-100 重疊率、Kendall τ、ΔnDCG@10。預期差異來源包含 Lucene 壓縮文件長度編碼（有損）、idf 公式細節不同。報告需說明差異來源；門檻見 D-15。
3. **BM25F 兩種變體在報告中分開呈現**（定義見 §6）。
4. **未標註文件**：WANDS 標註來自候選池；QE 撈到的「真的相關但未標註」文件會被當成不相關，QE 的效果可能被低估。必須同時報告 judged@k；加分項再報 condensed-list。
5. **LLM prompt 不得使用任何 test query 或其 qrels**（480 個 query 全部是 test），否則資料洩漏。
6. **LLM 可能見過 WANDS 商品文字**：報告需聲明，並以人工抽樣檢查是否直接複述商品名。
7. **Demo 快取隔離**：demo 對自由輸入的 query 可即時呼叫 LLM（D-28），結果只寫入 `output/cache/llm_demo/`；480 個 WANDS query 在 demo 中優先讀正式快取。`llm_demo/` 的內容不得進入任何 run、評估或 `reproduce` 子命令。

## 10. 評估協議

| 項目 | 設定 | 備註 |
|---|---|---|
| 主指標 | nDCG@10 | |
| 副指標 | Recall@100、MAP、judged@10 | MAP 截斷深度見 D-24 |
| 分級映射 | Exact=2、Partial=1、Irrelevant=0（預設） | 預設值，可在 config 修改（D-23）；nDCG 對 gain 的線性縮放不敏感，非線性映射則會改變結果 |
| 二元指標門檻 | grade ≥ 1 視為相關（預設） | 預設值，可在 config 修改（D-23）；備選：只算 Exact，需於報告說明 |
| 未標註文件 | 視為不相關（標準做法） | 見 §9-4 |
| 資料切分 | 480 個 query 全部當 test，**不調參** | 主表只用 §6 的固定值；任何參數掃描一律稱「敏感度分析」 |
| 5-fold CV（加分） | 只回答「若允許調參，欄位權重還能進步多少」 | 每個 query 的分數都來自沒看過它的 fold 所選出的參數；另表呈現，不取代主表 |
| Baseline | BM25（串接全部欄位） | 所有 QE 方法的比較基準 |
| 顯著性檢定 | paired test，α = 0.05 | 多重比較校正見 D-26 |
| 贏/輸/平 | \|Δ nDCG@10\| < ε 視為平 | ε 見 D-27 |
| Baseline 健全性 | 與 Pyserini 比對結果及 ranx 對照 | 異常 → 停下查 bug |
| 負面結果 | 允許，並視為有效交付 | 重點是解釋「為什麼」 |

## 11. 設定檔範例（示意）

```toml
# config.toml（共用設定，進版控；各區段由該區段的模組負責人維護，見 §1）
[data]
dataset = "wands"
raw_dir = "dataset/raw"
license_file = "dataset/LICENSE"
processed_dir = "output/processed/wands"

[analyze]                 # 本區段的 hash 即 analyzer_ver
stemming = true           # 細節依 D-10

[rank]
k1 = 1.2                  # §6
b = 0.75                  # §6

[rank.field_weights]      # §6（僅 bm25f_* 使用）
name = 3
class = 2
category = 2
features = 1
description = 1

[qe]
expansion_dir = "output/expansions"
# lambda_rocchio / lambda_rm3 / lambda_llm：⏳ 待 B 定值（D-19～D-21）

[eval]                    # 成員 B 維護（T06-01）
grade_map = { Exact = 2, Partial = 1, Irrelevant = 0 }
binary_threshold = 1

[paths]
fixtures_dir = "fixtures"
runs_dir = "output/runs"

[output]
depth = 1000
seed = 42

# 實驗網格（T04-03 讀取，成員 A 維護）
[[experiments]]
run_name = "wands__bm25__none__base"
model = "bm25"
qe = "none"

[[experiments]]
run_name = "wands__bm25__llm_v1__lam05"
model = "bm25"
qe = "llm"
expansion_file = "output/expansions/llm__MODEL_ID__v1.jsonl"
lambda = 0.5              # 示意值；實際以 D-19 為準
```

```toml
# config.local.toml.example：複製成 config.local.toml（不進版控）後修改；逐鍵覆寫 config.toml
[llm]
api_key_env = "LLM_API_KEY"   # 或直接填 key；此檔不進版控
# 本機路徑覆寫，例如 Pyserini 需要的 JAVA_HOME
```
