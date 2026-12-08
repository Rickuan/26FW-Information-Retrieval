# Hybrid RAG Question-Answering System (HW3)

> **語料集**：ClueWeb09 English 子集 `04.warc`（TREC ID `clueweb09-en0000-04-*`，N = 34,786 篇 Web 文件），經 `tools/inject_warc.py` 埋入成員學號驗證句後產生 `04_injected.warc`  
> **環境**：Python ≥ 3.12、`uv`（於 `HW3/` 執行）、Ollama ≥ v0.11.10  
> **輸出目錄規範**：單數型 `HW3/output/`（本地生成不進版控）

## 0. 成員分工與貢獻

> **分工（依學號）**：
> 1. **115598067（A 線）**：`hwlib` 移植與設定契約 (`config.py`, `hw_bridge.py`, `inject_warc.py`)、文件與段落儲存 (`docstore.py`, `passages.py`)、向量化與索引建置 (`embed.py`, `vectorstore.py`, `build.py`, `main.py`)、詞彙檢索與混合合併 (`lexical.py`, `fusion.py`, `retrieve.py`，含 A6 每路第 1 名保證)
> 2. **115598022（B 線）**：LLM 與提示詞管線 (`llm.py`, `prompt.py`)、語意檢索串接 (`semantic.py`)、查詢 CLI (`cli.py`)、自動化評估與分析 (`evaluate.py`)、系統文件 (`README.md`, `REPORT.md`) 與展示打包
> 3. **共同負責**：`eval/testset.jsonl` 測試集建置、全量參數調校與實驗分析、乾淨環境重現驗證
> 4. **GitHub Repo**: https://github.com/Rickuan/26FW-Information-Retrieval （全量預建 `index/` 與 `store/` 可至 [GitHub Release (HW3)](https://github.com/Rickuan/26FW-Information-Retrieval/releases/tag/HW3) 下載）

---

## 1. 系統簡介

本系統在 HW1/HW2 詞彙檢索基礎上實作 **Hybrid RAG 問答系統**：

```text
query
 ├─▶ 詞彙路：stop+stem → HW2 VSM (ltc.ltc) → top-20 篇 → 每篇挑最佳 passage
 └─▶ 語意路：embeddinggemma → FAISS (cosine) → top-20 passage → 依 docid 去重
       ▼
  RRF 合併 (k=60) + 語意門檻 (≥ 0.30) + 每路第 1 名保證 → top-5 → Prompt (附引用 ID) → qwen3:8b
```

- 支援四種查詢模式：`none`（無 RAG 對照）、`lexical`（詞彙）、`semantic`（語意）、`hybrid`（預設混合檢索），並提供 `--compare` 並列輸出無 RAG 與 Hybrid RAG 結果及引用來源（`clueweb09-en0000-04-*`）。

---

## 2. 環境與套件安裝

所有指令皆於 **`HW3/` 目錄下**執行：

1. **安裝 Python 相依套件**（鎖定 `charset-normalizer==3.5.2`，確保 HTML 解碼與 HW2 一致）：
   ```bash
   cd HW3
   uv sync
   ```
2. **下載 NLTK `stopwords` 語料**：
   ```bash
   uv run python -c "import nltk; nltk.download('stopwords')"
   ```
3. **安裝並啟動 Ollama（需 ≥ v0.11.10）與拉取模型**：
   ```bash
   ollama pull qwen3:8b
   ollama pull embeddinggemma
   ```

---

## 3. 資料準備與索引建置

### 3.1 語料放置與驗證句注入

1. 將原始 ClueWeb09 語料放至 `HW3/dataset/04.warc`。
2. 依 `config.toml` 的 `[[inject.tokens]]` 注入成員學號驗證句，產生 `HW3/dataset/04_injected.warc`：
   ```bash
   uv run python tools/inject_warc.py
   ```
   - 開發期若需比對詞彙索引，可使用 `HW2/src/search.py` 對 `HW2/index` 進行檢查；`HW3` 重建出的 `lexicon.tsv`、`postings.bin`、`doc_map.json`、`doc_norms.bin` 與 HW2 逐位元組等價。

### 3.2 建置索引與向量庫

> 若已從 [GitHub Release (HW3)](https://github.com/Rickuan/26FW-Information-Retrieval/releases/tag/HW3) 下載預建的 `HW3/index/` 與 `HW3/store/`，解壓至 `HW3/` 後即可直接查詢，無需重新建置。

`main.py build` 依序執行 `index` → `norms` → `docstore` → `embed` → `vectorstore`：

```bash
# 快速驗證 / 開發用（僅建置前 200 篇至 HW3/fixtures/，約 40 秒）
uv run python src/main.py build --limit 200

# 全量建置（34,786 篇、123,251 個 passages 至 HW3/index/ 與 HW3/store/，約 46 分鐘）
uv run python src/main.py build
```

- **斷點續跑**：已完成的階段自動略過；`embed` 階段每批寫入 checkpoint（`store/embed_ckpt/`），中斷後直接重跑 `build` 即可從斷點續跑。
- **強制重建**：若修改了 `config.toml` 的切段或 embedding 設定，需加上 `--force` 清除舊產物後重建。

---

## 4. 查詢與評估

### 4.1 單題查詢與對照（`query`）

```bash
# 預設 Hybrid RAG 查詢
uv run python src/main.py query "Who designed the Italian-style stepped fountain on the hillside above Oakland's lake in the 1920s?"

# 並列比較「無 RAG」與「Hybrid RAG」（作業展示截圖格式）
uv run python src/main.py query "115598067" --compare

# 切換模式（none / lexical / semantic / hybrid）或指定 top-k、顯示 passage 原文、互動模式
uv run python src/main.py query "115598022" --mode lexical --k 5 --show-context
uv run python src/main.py query --interactive
```

### 4.2 批次評估（`eval`）

對 `eval/testset.jsonl`（8 題 fact 含 4 題 paraphrase + 2 題 token，共 10 題）執行檢索指標計算（Hit@1、Hit@5、MRR）與生成對照，結果輸出至 `HW3/output/retrieval_eval.md` 與 `HW3/output/compare.md`：

```bash
uv run python src/main.py eval
```

### 4.3 本機覆寫設定（`config.local.toml`）

複製 `config.local.toml.example` 為 `config.local.toml`（不進版控），可進行本機設定覆寫：
- 設定 `[runtime] use_fixtures = true` 可讓 `query` 與 `eval` 改讀 `HW3/fixtures/`（須先跑過 `build --limit 200`）。
- 開發時可覆寫 `[llm] model = "qwen3:1.7b"` 加速測試（最終評估仍使用 `qwen3:8b`）。
- **限制**：禁止覆寫 `[embed]`、`[paths]` 與 `[[inject.tokens]]`，否則 `rag/config.py` 會拋出 `ConfigError`。

---

## 5. 系統特色、困難與實測摘要

- **Hybrid RRF + 語意門檻（0.30）+ 每路第 1 名保證**：純數字學號在語意模型不具語意（最高 cosine ≈ 0.28），門檻 0.30 成功擋除語意雜訊；而每路第 1 名保證（`k ≥ 3`）救回僅被語意路排第 1 的 paraphrase 題 `f07`。
- **全量實測表現**（`qwen3:8b`、`k_each=20`、`k_final=5`）：
  - 檢索 Hit@5：全部 10 題 **0.900**（fact **0.875**、fact-paraphrase **1.000**、token **1.000**）。
  - 生成答對率：**無 RAG 0/10 vs Hybrid RAG 8/10**（無 RAG 全部捏造或誤判；Hybrid RAG 8 題正確且引用精確，剩餘 2 題 `f04`/`f08` 因 prompt 缺少答案而誠實回覆不知）。
- 詳細系統架構設計、困難排除（如 `charset-normalizer` 版本、`DistanceStrategy` 匯入陷阱、RRF 同分排序）與誤差分析請見 [REPORT.md](REPORT.md)。

---

## 6. 單元測試

```bash
cd HW3
for f in src/rag/*.test.py; do uv run python "$f" || break; done
```

---

## 7. 查詢對照展示（`--compare`）

使用 `uv run python src/main.py query "<question>" --compare` 產生之無 RAG 與 Hybrid RAG 並列輸出截圖（測試題目來自 [eval/testset.jsonl](eval/testset.jsonl)）：

| 截圖 | 題號 / 類型 | 展示重點（Denote） |
|---|---|---|
| `t01-compare.png` | `t01` / Token（`115598067`） | 無 RAG 誤判為純數字；Hybrid 透過詞彙精確命中並由語意門檻（0.30）擋除雜訊 |
| `t02-compare.png` | `t02` / Token（`115598022`） | 同上，驗證成員 B 學號注入句可正確檢索與引用 |
| `f01-compare.png` | `f01` / Fact（字面） | 無 RAG 捏造時間；Hybrid 檢索並正確回答 `50 minutes` 且附 TREC ID |
| `f02-compare.png` | `f02` / Fact（Paraphrase） | 問句改寫後仍命中 `Thinkspace Gallery` |
| `f06-compare.png` | `f06` / Fact（Paraphrase） | 問句未出現人名，語意路命中並回答 `Howard Gilkey` |
| `f07-compare.png` | `f07` / Fact（Paraphrase） | **每路第 1 名保證**實例：語意第 1 名原被同站多頁擠出前 5，啟用後成功救回並答對 `24 October 1994` |

### `t01`：學號驗證句與語意雜訊過濾
![t01 compare](docs/images/t01-compare.png)

### `f07`：Paraphrase 與每路第 1 名保證
![f07 compare](docs/images/f07-compare.png)

<details>
<summary>展開其餘對照截圖（t02 / f01 / f02 / f06）</summary>

#### `t02`：學號 `115598022`
![t02 compare](docs/images/t02-compare.png)

#### `f01`：Fact 字面問答
![f01 compare](docs/images/f01-compare.png)

#### `f02`：Fact Paraphrase
![f02 compare](docs/images/f02-compare.png)

#### `f06`：Fact Paraphrase
![f06 compare](docs/images/f06-compare.png)

</details>
