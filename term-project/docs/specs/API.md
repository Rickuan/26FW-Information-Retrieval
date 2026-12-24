# 引擎介面（API）

> 給成員 B：Rocchio、RM3、LLM 後處理、composer、評估與分析只透過本文件的介面存取索引與文字處理（CONTRACTS §5）。規格以 [CONTRACTS](CONTRACTS.md) 為準；本文件說明怎麼呼叫。
> 提供兩種引擎，介面相同：fixture 上的 **stub 引擎**（T00-03，暴力法參考實作）與**正式引擎** `open_engine("index")`（T02-03 起；D-33）。兩者實作本文件的全部介面（四個 model、`explain`、`doc`），通過同一組契約測試（`qe_ir.core.testing.EngineContract`），fixture 上分數一致（誤差 ≤ 1e-6）；換引擎時呼叫端不用改。

## 快速開始

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # 測試檔的匯入方式，見 CONTRACTS §1.2

from qe_ir import api

engine = api.open_engine("stub")            # fixture 的 10 篇文件；k1、b、欄位權重取自 config.toml [rank]
# WANDS：engine = api.open_engine("index")    # 正式引擎，載入 index build 建好的索引（README 快速開始）

api.analyze("Red Velvet Sofas")             # ['red', 'velvet', 'sofa']
engine.search_text("red sofa", "bm25", k=3)
# [('25', 3.770929...), ('3', 3.736135...), ('41', 1.431177...)]

engine.search({"red": 0.25, "sofa": 0.5, "velvet": 0.25}, "bm25", k=3)   # 加權 query（composer 的輸出）
engine.doc_vector("3", "name")              # {'red': 1, 'velvet': 1, 'sofa': 1}
st = engine.collection_stats()              # contents 欄位的 N、df、cf、總詞數、平均長度
st.num_docs, st.df["sofa"], st.lm("sofa")   # (10, 4, 0.05479...)
engine.explain({"red": 1.0}, "3", "bm25f_b").items   # 每個 (詞, 欄位) 的分數拆解
engine.doc("3")["name"]                     # 'red velvet sofa'（原始欄位，僅供顯示）
```

## 介面一覽

| 介面 | 呼叫方式 | 對應 CONTRACTS §5 |
|---|---|---|
| 斷詞 | `api.analyze(text)`、`api.analyzer_ver()` | `analyze` |
| 取得引擎 | `api.open_engine(kind="stub", corpus_path=None, cfg=None)`；`kind` 為 `"stub"` 或 `"index"` | — |
| 檢索 | `engine.search(query, model, k=1000)` | `search` |
| 文字檢索 | `engine.search_text(text, model, k=1000)` | `search_text` |
| 文件向量 | `engine.doc_vector(docid, field="contents")` | `doc_vector` |
| 集合統計 | `engine.collection_stats(field="contents")` | `collection_stats` |
| 分數拆解 | `engine.explain(query, docid, model)` | `explain` |
| 全部 docid | `engine.docids()` | — |
| 商品原始欄位（僅供顯示） | `engine.doc(docid)` | — |
| 引擎的 analyzer 版本 | `engine.analyzer_ver` | — |

常數（`qe_ir.core.api`）：`MODELS = ("vsm", "bm25", "bm25f_a", "bm25f_b")`；`FIELDS = ("name", "class", "category", "description", "features")`；`ALL_FIELDS = FIELDS + ("contents",)`；`SCORE_DECIMALS = 6`。

## `api.analyze(text: str) -> list[str]`

**全系統唯一的文字處理**。擴展詞、回饋文件的詞、LLM 輸出的詞都必須經過它，否則會和索引的詞彙對不上（CONTRACTS §9-1）。

- 回傳 token 清單，保留順序與重複（要 tf 就自己 `Counter`）。空字串回傳 `[]`。
- **只接受原始文字，不得對它的輸出再呼叫一次**。Porter 不是冪等的：`analyze("farmhouse")` → `['farmhous']`，但 `analyze("farmhous")` → `['farmhou']`；WANDS 約 2% 的詞彙會這樣改變，有些甚至變成停用詞而消失（`ups` → `up` → `[]`）。因此：
  - Rocchio／RM3 的擴展詞取自 `doc_vector`／`collection_stats`，本身就是索引詞，**直接使用**，不要再過 `analyze()`。
  - LLM 擴展詞：對 LLM 的原始輸出（`raw`）呼叫一次 `analyze()`。
  - UI 高亮：對商品原文呼叫 `analyze()`，再和 query 的詞比對；不要反過來分析詞。
- 規則（D-10，細節見 `src/qe_ir/engine/analyze.py` docstring）：去重音（`décor` → `decor`）、轉小寫；英寸與英尺的各種寫法正規化為 `inch`、`foot`（`36"`、`36 ''`、`36 in`、`36 inches` → `36 inch`；`5'`、`5 ft.`、`6 feet` → `foot`；`3 in 1` 的 `in` 不轉換）；黏在一起的 `18x18`、`7qt` 拆開，型號（`e12`、`w003096809`）不拆；小數 `72.5` 與分數 `3/4` 為單一 token，連字號、`/`、`|`、`:` 為分隔；nltk 英文停用詞；Porter stemming。例：`'fawkes 36" blue vanity'` → `['fawk', '36', 'inch', 'blue', 'vaniti']`。
- 設定在 `config.toml` 的 `[analyze]`（`stemming`、`stopwords`、`units`）；設定或規則一改，`analyzer_ver` 就改變。
- nltk 停用詞資料不存在時會自動下載一次；離線無法下載時 raise `RuntimeError`，請執行 `uv run python -m nltk.downloader stopwords`。

`api.analyzer_ver() -> str`：目前 analyzer 設定與規則版本的 hash（例 `"a2-e6fa669f1b33"`）。寫 expansion 檔時填入 `meta.analyzer_ver`；版本不同的擴展檔視為失效（CONTRACTS §3）。

## `api.open_engine(kind="stub", corpus_path=None, cfg=None) -> Engine`

- `kind`：`"stub"`（預設）或 `"index"`（正式引擎，D-33）。
- `corpus_path`：corpus.jsonl（CONTRACTS §2 格式）。
  - `"stub"`：`None` 時用 fixture 的 `processed/corpus.jsonl`。
  - `"index"`：`None` 時**載入磁碟上的索引** `[index] dir/{dataset}/{analyzer_ver}/`（不存在時 raise `FileNotFoundError`，請先執行 `uv run python src/main.py index build`）；有給時在記憶體中由該 corpus 建索引（測試、fixture 用，不寫入磁碟）。
- `cfg`：`qe_ir.core.config.Config`；`None` 時讀 `config.toml`（加上 `config.local.toml` 覆寫）。k1、b、欄位權重取自 `[rank]`；analyzer 取自 `[analyze]`。

stub 每次查詢都會掃過全部文件，只適用於 fixture 規模，不要拿它跑 WANDS；WANDS 請用 `open_engine("index")`（載入約 0.3 s）。

```python
engine = api.open_engine("index")                                   # WANDS（需先 index build）
engine = api.open_engine("index", corpus_path=fixture_path("processed", "corpus.jsonl"))  # fixture，在記憶體中建
```

## `engine.search(query, model, k=1000) -> list[tuple[str, float]]`

| 參數 | 說明 |
|---|---|
| `query` | `dict[str, float]`：詞 → 權重。詞應為 `analyze()` 的輸出；不在詞彙中的詞貢獻 0。權重必須是**有限的非負數**；權重 0 的詞會被忽略。尺度不影響排序（例：tf 或正規化後的權重皆可） |
| `model` | `"vsm"`、`"bm25"`、`"bm25f_a"`、`"bm25f_b"`（定義見 CONTRACTS §6） |
| `k` | 最多回傳幾筆，≥ 1 的整數 |

**計分**：`score(d) = Σ_t w_t · term_score(t, d)`，對 query 權重是線性的。權重整體乘 c，分數也乘 c；兩個 query 相加，分數也相加。

**回傳**：`[(docid, score), ...]`，最多 k 筆，**只含分數 > 0 的文件**（沒有任何 query 詞命中的文件不會出現；結果可能少於 k 筆或為空）。docid 是字串；score 是 `float`，保留完整精度。

**排序規則**（CONTRACTS §5）：

1. 分數**四捨五入到 6 位小數**（`SCORE_DECIMALS`）後降冪；
2. 同分時 docid **以字串**升冪（所以 `"100"` 排在 `"21"` 前面）。

排序用的 key 是 `api.sort_key((docid, score))`；自己合併或重排結果時請用 `api.rank(scores, k)`，才會和引擎及 run 檔一致。

**錯誤**：未知 model、k 不是 ≥ 1 的整數、權重為負數／NaN／inf／非數字、詞為空字串 → `ValueError`；query 不是 dict → `TypeError`。

```python
engine.search({"pillow": 1.0}, "bm25")
# [('100', 2.159815...), ('21', 2.159815...), ('30', 1.187270...)]   # 100 與 21 內容相同 → 同分，依字串排序
```

## `engine.search_text(text, model, k=1000)`

等同 `engine.search(dict(Counter(api.analyze(text))), model, k)`：以原始 tf 當權重。

## `engine.doc_vector(docid, field="contents") -> dict[str, int]`

文件某個欄位的 term → tf，詞來自 `analyze(欄位文字)`。`field` 為 `ALL_FIELDS` 之一；`contents` 的向量等於五個欄位向量相加。

**錯誤**：未知 docid → `KeyError`；未知欄位 → `ValueError`。

## `engine.doc(docid) -> dict[str, str]`

商品在 corpus.jsonl（CONTRACTS §2）的原始欄位，**僅供顯示**（Web demo 的商品卡片）：`{"id", "name", "class", "category", "description", "features"}`，值為未經 `analyze()` 的原文，缺值為空字串；不含 `contents`。計分、統計與擴展詞一律走 `search`、`doc_vector`、`collection_stats`，不要拿 `doc()` 的文字自己算（CONTRACTS §5-1）。

- 每次呼叫回傳新的 dict，修改它不影響引擎。
- stub：直接回傳建構時讀入的 corpus 紀錄。
- 正式引擎：第一次呼叫時讀入索引 meta 記錄的 corpus（`meta.corpus.path`），並比對 `meta.corpus.sha256`（WANDS 約 0.5 s，之後查表）；在記憶體中建的索引用建索引時的 corpus。

**錯誤**：未知 docid → `KeyError`。正式引擎另有：索引沒有記錄 corpus、corpus 檔不存在，或 sha256 與建索引時不同 → `RuntimeError`（corpus 改過，請重新執行 `index build`）。

```python
engine.doc("3")
# {'id': '3', 'name': 'red velvet sofa', 'class': 'Sofas|Sectionals', 'category': 'Furniture / Living Room Furniture / Sofas', ...}
```

## `engine.collection_stats(field="contents") -> CollectionStats`

| 屬性／方法 | 說明 |
|---|---|
| `field` | 欄位名稱 |
| `num_docs` | N（全部文件數，含該欄位為空的文件） |
| `df` | `Mapping[str, int]`：詞 → 含該詞的文件數 |
| `cf` | `Mapping[str, int]`：詞 → 全部文件中的出現次數 |
| `total_terms` | 該欄位的總詞數（= Σ cf） |
| `avg_len` | 平均長度 = `total_terms / num_docs` |
| `lm(term)` | collection LM：P(term \| C) = `cf / total_terms`；未出現的詞回傳 0 |

RM3 的平滑與 Rocchio 的 idf 請用這裡的數字，不要自己掃 corpus。

## `engine.explain(query, docid, model) -> Explanation`

| 型別 | 欄位 |
|---|---|
| `Explanation` | `docid`、`model`、`score`、`items: tuple[ExplanationItem, ...]`、`total()` |
| `ExplanationItem` | `term`、`field`、`query_weight`（= w_t）、`contribution`、`details`（tf、df、idf、len、avglen 等，供顯示用） |

- `score` 與 `sum(i.contribution for i in items)` 都等於 `search` 給同一篇文件的分數（CONTRACTS §5）。
- `field`：`vsm`、`bm25` 只有 `contents`；`bm25f_b` 為各欄位的 `w_f · BM25_f`；`bm25f_a` 先合併 tf 再飽和，本身不可加，因此依各欄位對 tf̃ 的貢獻**按比例分配**（加總仍等於分數）。
- 文件不含任何 query 詞時：`score == 0.0`、`items == ()`。未知 docid → `KeyError`；未知 model 或不合法的 query → `ValueError`（同 `search`）。
- `items` 依詞（字串）排序，同一詞內依欄位順序（`FIELDS`）；stub 與正式引擎的拆解逐項相同。正式引擎的拆解以純 Python 逐項重算，不依賴檢索用的向量化計算。

## 測試 helper（`qe_ir.core.testing`）

| 函式 | 說明 |
|---|---|
| `fixture_path(*parts)` | fixture 檔案路徑，例：`fixture_path("processed", "qrels.tsv")` |
| `load_corpus()`、`load_queries()`、`load_qrels()` | 讀 fixture 的 corpus、queries（`[{"qid","query","query_class"}]`）、qrels（`qid → docid → grade`） |
| `load_expansions(method)` | 讀 `expansions/{method}__fixture.jsonl`（rocchio、rm3、llm） |
| `reference_engine()` | fixture 上的 stub 引擎（不讀 `config.local.toml`） |
| `fixture_vocabulary()` | fixture 索引（contents）的詞彙表 |
| `regenerate_fixture_expansions(write=False)` | `analyzer_ver` 改變後重產假 expansion（見 [fixtures/README.md](../../fixtures/README.md)） |
| `test_config()` | 測試用設定（只讀 `config.toml`） |

fixture 的內容見 [fixtures/README.md](../../fixtures/README.md)。

## Run 檔（`qe_ir.experiments.runs`，T00-04）

產生 run 時請用這裡的函式，格式與排序才會一致（CONTRACTS §2、§4、§5）：

```python
from qe_ir import runs
results = {q["qid"]: engine.search(final_query[q["qid"]], "bm25") for q in queries}
path = runs.write_run(runs.run_path(runs_dir, "wands__bm25__rocchio__lam05"), results,
                      "wands__bm25__rocchio__lam05", depth=cfg.get("output", "depth"))
meta = runs.build_meta("wands__bm25__rocchio__lam05", cfg.data, cfg.get("output", "seed"),
                       api.analyzer_ver(), inputs=[corpus, queries, expansion_file], root=cfg.root,
                       extra={"model": "bm25", "qe": "rocchio", "lambda": 0.5})
runs.write_meta(path, meta)
runs.read_run(path)          # qid → [(docid, score)]；格式不合格時 raise RunFormatError
```

- `write_run` 會依上述排序規則重排、截斷為 depth 筆，score 寫成 6 位小數，tag 等於 run 名稱，qid 依字串排序；沒有結果的 qid 不寫出任何列。
- meta 記錄 config 快照（名稱含 key／secret／token／password 的值會遮蔽，`*_env` 除外）、git commit 與是否有未提交變更、seed、時間、輸入檔 sha256、`analyzer_ver`。

## 需要成員 B 確認的事項

1. **同分的定義**：分數四捨五入到 6 位小數後相等即視為同分（run 檔也寫 6 位）。理由是 stub 與正式引擎的浮點誤差不應改變名次。
2. **docid 以字串排序**：CONTRACTS 規定 docid 為字串，所以 `"100"` < `"21"`。另外注意 trec_eval 會**忽略 rank 欄**，自行依分數排序，同分時以 docid 字串**降冪**排列；ranx 的同分處理我還沒有確認。同分的文件在評估工具中的名次可能和 run 檔不同。fixture 的 21 與 100 就是這種情況，請在 T06-02 決定是否需要處理。
3. **只回傳分數 > 0 的文件**：沒有命中任何 query 詞的文件不會出現在結果中，run 檔每個 query 可能少於 1000 筆。CONTRACTS §2、§5 已改為「最多 1000 筆（只輸出分數 > 0 的文件）」（DECISIONS 2026-12-15），請確認評估工具接受不足 1000 筆或沒有任何列的 query。
4. **query 權重不得為負**：負權重會 raise `ValueError`。CONTRACTS §3 規定 expansion 的負權重先截為 0，因此正常流程不會遇到；若 Rocchio 需要負回饋，請在 expansion 階段處理。
5. **fixture qrels 的去重規則**：`(3, 56)` 有矛盾的標註（Exact／Partial），fixture 暫定取最高 grade。WANDS 有 14 組這種情況，規則請隨 D-23 決定（`docs/reports/data_report.md` 待決事項 1）。
6. **`collection_stats` 的命名**：CONTRACTS 寫「N、df、cf、總詞數、平均長度、collection LM」，對應的名稱為 `num_docs`、`df`、`cf`、`total_terms`、`avg_len`、`lm(term)`。
