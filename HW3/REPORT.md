# HW3 系統設計與實驗說明（一頁報告）

> **課程**：26FW Information Retrieval HW3 — LLM + RAG（Hybrid Retrieval）  
> **測試集**：`eval/testset.jsonl`（8 題 fact 含 4 題 paraphrase + 2 題成員學號 token，共 10 題；模型 `qwen3:8b`、`embeddinggemma`）

---

## 1. 主要特色

- **Hybrid RRF 檢索 + 語意門檻過濾 + 每路第 1 名保證**：詞彙路（沿用 HW2 VSM `ltc.ltc`）與語意路（`embeddinggemma` + FAISS cosine）各取前 20 篇，以 RRF（$k=60$）依文件合併取前 5 篇。只出現在語意路且 cosine $< 0.30$ 的文件予以過濾，成功將學號題 References 的語意雜訊從 2–3 篇降至 0 篇。另加入「每路第 1 名保證」（`k ≥ 3` 啟用），確保兩路各自的第一名不被兩路共識的同站多頁文件擠出前 5 名，實測救回 paraphrase 題 `f07`。
- **可追溯的引用來源與無 RAG 對照**：Prompt 強制僅依檢索段落作答並以 `[clueweb09-en0000-04-*]` 標註來源，無答案時回答不知；`main.py query --compare` 與 `eval` 並列無 RAG 與 Hybrid RAG 輸出。
- **可續跑建置與與 HW2 等價**：`main.py build` 支援階段跳過與 embedding 批次 checkpoint（中斷續跑與一次跑完逐位元組一致）；`hwlib` 重建的詞彙索引與 HW2 逐位元組等價。

### 全量檢索與生成評估（`k_each=20`, `k_final=5`, `semantic_min_score=0.30`）

| 分組（題數） | Lexical Hit@5 / MRR | Semantic Hit@5 / MRR | Hybrid Hit@5 / MRR | 無 RAG vs Hybrid 答對數 |
|---|---:|---:|---:|---:|
| 全部（10 題） | 0.700 / 0.625 | 0.800 / 0.683 | **0.900 / 0.720** | **0/10 vs 8/10** |
| Fact（8 題） | 0.625 / 0.531 | 0.875 / 0.792 | **0.875 / 0.650** | 0/8 vs 6/8 |
| Fact - Paraphrase（4 題） | 0.750 / 0.562 | 1.000 / 1.000 | **1.000 / 0.675** | 0/4 vs 4/4 |
| Token 學號（2 題） | 1.000 / 1.000 | 0.500 / 0.250 | **1.000 / 1.000** | 0/2 vs 2/2 |

> 無 RAG 時 `qwen3:8b` 對 fact 題全數捏造答案、對學號題誤判為數字或算式（0/10）；Hybrid RAG 答對 8/10 且引用正確，其餘 2 題（`f04` 答案在相鄰 passage、`f08` 短問句未進兩路前 5/20）誠實回覆不知、未捏造。

---

## 2. 主要困難與解法

1. **`charset-normalizer` 版本影響 HTML 解碼**：3.5.3 版讓 29 篇文件解碼結果與 HW2 不同。解法：於 `pyproject.toml` 鎖定 `charset-normalizer==3.5.2`。
2. **`DistanceStrategy` 匯入陷阱**：從 `langchain_community.vectorstores` 匯入會取到 kinetica 同名 enum 導致靜默建為 L2，且 `load_local` 不保存距離設定。解法：改從 `.vectorstores.utils` 匯入並於載入時重複傳入，驗證索引為 `IndexFlatIP`。
3. **RRF 同分與純數字 token 語意失效**：不同路同名次常同分，原依 `docid` 排序曾漏掉 gold；純數字學號在語意路最高 cosine 僅約 0.28。解法：以 `Fraction` 精確比較分數，同分依「兩路皆有 > 僅詞彙 > 僅語意 > docid」排序，並以語意門檻 0.30（介於雜訊 ≤ 0.28 與語意獨有 gold ≥ 0.44 之間）擋除雜訊。
4. **單一路 gold 被兩路共識文件壓低**：`f07` 為語意第 1 名，但因同站 14 頁同時出現在兩路而被 RRF 擠至第 15 名（兩路出現至少得 $1/80+1/80=0.0250 > 1/61 \approx 0.0164$）。解法：實作每路第 1 名保證規則，將 Hybrid Hit@5 由 0.800 提升至 0.900、生成由 7/10 提升至 8/10。

---

## 3. 執行環境需求

- **Runtime / 工具**：Python ≥ 3.12、`uv`（於 `HW3/` 執行 `uv sync`）、NLTK `stopwords`、Ollama ≥ v0.11.10
- **本地模型**：`qwen3:8b`（LLM，`disable_thinking = true`、`num_ctx = 8192`）、`embeddinggemma`（768 維 embedding，查詢時設 `num_gpu=0` 避免與 LLM 搶顯存）
- **語料**：ClueWeb09 `04.warc` 放於 `HW3/dataset/04.warc`，執行 `tools/inject_warc.py` 生成 `04_injected.warc` 後以 `src/main.py build` 建置（或從 [GitHub Release (HW3)](https://github.com/Rickuan/26FW-Information-Retrieval/releases/tag/HW3) 下載預建 `index/` 與 `store/`）。

---

## 4. 組員分工表

| 學號 | 負責線別 | 主要負責項目 |
|---|---|---|
| **115598067** 施宥丞 | A 線（建置與檢索核心） | `hwlib` 移植、`config.py`、`hw_bridge.py`、`inject_warc.py`、`docstore.py`、`passages.py`、`embed.py`、`vectorstore.py`、`build.py`、`main.py`、`lexical.py`、`fusion.py`、`retrieve.py`（含每路第 1 名保證） |
| **115598022** 顏睿寬 | B 線（查詢、評估與交付） | `llm.py`、`prompt.py`、`semantic.py`、`cli.py`（`query` 與 `--compare`）、`evaluate.py`（`eval` 與 `compare.md`/`retrieval_eval.md`）、`README.md`、`REPORT.md`、展示截圖與作業打包 |
| **共同負責** | C 線（整合與實驗） | `eval/testset.jsonl` 建置、全量 `eval` 調參與誤差分析、乾淨環境重現驗證 |
