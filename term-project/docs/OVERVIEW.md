# 專案全貌

> 本專案以**已繳交的 proposal** 為準。規格細節見 [CONTRACTS.md](specs/CONTRACTS.md)，決策見 [DECISIONS.md](specs/DECISIONS.md)。

## 一句話定義

在電商商品搜尋（WANDS 資料集）上，以**團隊自寫的 BM25（串接全部欄位）為 baseline**，比較 **Rocchio PRF、RM3、LLM Query Expansion** 的效果，並用**逐 query 分析**說明 QE 在哪些 query 上有效、哪些上有害；另比較 TF-IDF VSM 與兩種欄位加權 BM25。

## 研究問題

| ID | 問題 | 範圍 |
|---|---|---|
| RQ1 | Rocchio、RM3、LLM-QE 相較 BM25 baseline 是否顯著提升 nDCG@10、Recall@100、MAP？ | 必做 |
| RQ2 | QE 的收益與風險分布在哪些 query（例如短 vs. 長）？有哪些典型成功／失敗案例？ | 必做（贏/輸、分組、案例）；加分（擴展詞命中率、condensed-list） |
| RQ3 | 欄位加權（BM25F-a、BM25F-b）相較串接 BM25 是否有幫助？ | 必做（主表）；加分（欄位消融、BM25F-a 的 k1 敏感度） |
| RQ4 | 能否逐 query 決定是否擴展？（proposal：If time allows） | 加分 |

## 非目標

- 不訓練、不微調任何模型（LLM 只做 zero-shot 生成）。
- 不做線上部署；Web demo 在本機執行即可。
- 不做多語言；不追求超越 SOTA，重點是實驗設計與分析品質。
- 不使用 Pyserini 作為主引擎（只用於驗證 BM25）。
- ESCI 第二資料集、Dense／RRF／Rerank、評論詞挖掘 QE、第二個 LLM 不在 proposal 範圍，列為未來工作。

## 方法概述

| 類別 | 方法 | 一句話說明 |
|---|---|---|
| 排序 | TF-IDF VSM | 延續 HW2 的向量空間模型，作為參考 |
| 排序 | BM25 | 在串接全部欄位上計分，**所有 QE 方法的 baseline** |
| 排序 | BM25F-a | 先把各欄位 tf 加權合併，再做飽和 |
| 排序 | BM25F-b | 各欄位 BM25 分數加權相加 |
| QE | Rocchio | 團隊自寫的 PRF，以回饋文件的向量產生擴展詞 |
| QE | RM3 | 在團隊引擎上以 Python 實作的 relevance model PRF |
| QE | LLM-QE | LLM 生成擴展詞，輸出快取，prompt 不含 test query |

公式與固定參數見 [CONTRACTS §6](specs/CONTRACTS.md#6-排序模型定義)。

## 分工總則

- **成員 A**：資料解析、索引與 BM25F 排序、網頁介面（task 見 [TASKS_A](specs/TASKS_A.md)）
- **成員 B**：查詢擴展（PRF、LLM）、評估資料集建立、分析（task 見 [TASKS_B](specs/TASKS_B.md)）
- **共同**：報告、簡報、重現流程（`reproduce` 子命令）、結果總表（task 見 [TASKS_SHARED](specs/TASKS_SHARED.md)）

## 技術棧

| 用途 | 工具 |
|---|---|
| 主引擎（索引、排序、QE） | 團隊自寫 Python（`src/qe_ir/`，入口 `src/main.py`），延伸 HW1/HW2；結構以 HW3 為範本 |
| BM25 驗證 | Pyserini pretokenized 模式（需 Java；只用於驗證） |
| 評估 | 成員 B 的評估工具；ranx 或 pytrec_eval 作健全性檢查 |
| LLM | 依 D-17 |
| Web demo | Streamlit（D-29） |
| 設定 | `config.toml` + 不進版控的 `config.local.toml`（比照 HW3） |
| 套件管理與測試 | uv（`term-project/` 有自己的 `pyproject.toml`、`uv.lock`）；unittest，見 [CONTRACTS §1.2](specs/CONTRACTS.md#12-測試規則) |

## 設計原則

1. **契約優先**：模組只透過 CONTRACTS 的檔案格式與引擎介面溝通。
2. **Run 檔是評估的唯一輸入**。
3. **單一文字處理**：只有 `analyze()`。
4. **LLM 只在生成階段呼叫**；demo 有專用例外與獨立快取。
5. **Config 驅動**：不 hardcode 路徑、模型名、參數。
6. **參數先固定**：主表參數於任何實驗結果產生前固定；掃描一律稱「敏感度分析」。
7. **先評估後實驗**：評估工具先在 fixture 與 baseline 上驗證。
8. **每個 task 可用 fixture 獨立驗證**。

各原則的具體規定見 [CONTRACTS](specs/CONTRACTS.md)（§2 資料契約、§5 引擎介面、§9 技術注意事項、§10 評估協議）。

## 範圍

### 必做

proposal 明確承諾的所有內容：四種排序模型與 Pyserini 驗證；Rocchio、RM3、LLM-QE；nDCG@10、Recall@100、MAP、judged@10 與顯著性檢定；逐 query 贏/輸/平、分組（短 vs. 長等）、案例研究；Web demo（輸入 query，依 config 欄位清單並排，預設三欄：BM25／BM25F-b〔欄內切換〕、Rocchio／RM3〔欄內切換，D-45〕、LLM，含跨欄名次、WANDS query 下拉選單、標註與各欄 nDCG@10、即時 LLM）；報告、簡報、重現流程。即三個 TASKS 檔中「必做」段的全部 task。

### 加分（依優先順序；時間不足時從尾端開始刪）

| # | ID | 項目 | 負責 | 狀態 |
|---|---|---|---|---|
| | **第一層：直接回應 proposal 的 possible issues 或 If time allows** | | | |
| 1 | T06-05 | Condensed-list 評估（未標註文件） | B |
| 2 | T07-05 | 擴展詞命中率（query drift） | B |
| 3 | T07-06 | 逐 query oracle 上限 | B |
| 4 | T07-07 | 規則式選擇性擴展 | B |
| | **第二層：成員 A 的排序實驗** | | | |
| 5 | T04-03 | 實驗網格執行器 | A | ✅（`run --grid`；[T04 計畫](../plans/.done.T04-experiments.md)） |
| 6 | T04-04 | 效率（索引大小、建索引時間、延遲） | A | ✅（[efficiency](reports/efficiency.md)、D-06） |
| 7 | T04-05 | 欄位消融 | A | ✅（[rank_ablation](reports/rank_ablation.md)） |
| 8 | ~~T04-06~~ | ~~5-fold CV（欄位權重）~~ | A | ❌ 放棄（2026-12-23，D-38） |
| 9 | ~~T04-07~~ | ~~Stemming 消融~~ | A | ❌ 放棄（2026-12-23，D-38） |
| 10 | T05-12 | QE 疊在 BM25F 上（⏳ 待共同確認，D-22） | B |
| | **第三層：demo 加分功能與參數敏感度** | | | |
| 11 | ~~T03-02~~ | WANDS query 下拉選單、標註與各欄 nDCG@10 | A | ✅ 併入必做 T03-01（2026-12-22） |
| 12 | T05-09 | λ 敏感度 | B |
| 13 | T03-03 | Demo：原 query 詞與擴展詞高亮並列出權重 | A | ✅（[T03 計畫](../plans/.done.T03-demo.md)） |
| 14 | T03-04 | Demo：`explain()` 分數拆解 | A | ✅（[T03 計畫](../plans/.done.T03-demo.md)） |
| 15 | T04-08 | BM25F-a 的 k1 敏感度（2026-12-23 縮小範圍） | A | ✅（D-39、[k1_sensitivity](reports/k1_sensitivity.md)） |
| 16 | T05-10 | RM3 參數敏感度 | B |
| 17 | T05-11 | Rocchio 參數敏感度 | B |
| 18 | T03-05 | Demo：BM25F 欄或切換 | A | ✅（由 T03-01 欄位清單涵蓋） |
| 19 | ~~T03-06~~ | ~~Demo：查詢延遲顯示~~ | A | ❌ 放棄（2026-12-23，D-38） |
| | **第四層：其餘** | | | |
| 20 | T05-13 | Prompt 變體 + 擴展組成消融 | B |
| 21 | T05-14 | LLM-QE + RM3 疊加 | B |
| 22 | T05-15 | Pyserini RM3 交叉驗證 | B |
| 23 | T06-06 | Bootstrap 信賴區間 | B |

## 課程硬性日期

| 項目 | 日期 |
|---|---|
| 課堂報告開始 | 2026-12-16（本組時段：TBD） |
| 期末報告截止 | 2027-01-08 |

## 階段流程

1. **介面先行**：成員 A 最先交付介面文件與 fixture 上可執行的 stub 引擎（T00-03）。
2. **各自開發**：A 開發資料、引擎與 demo；B 在 fixture 與 stub 上開發 QE、評估與分析。替代品見 [CONTRACTS §8](specs/CONTRACTS.md#8-ab-交接表與接合點)。
3. **接合**：J1 QE 改跑真索引 → J2 UI 接上真的 QE → J3 結果合成總表。
4. **報告**：凍結實驗，完成報告、簡報與重現流程；之後依上方順序挑選加分項。

## 主要風險（可能性或影響為「高」）

| 風險 | 緩解 |
|---|---|
| 成員 B 等待 A 的介面而被卡住 | T00-03 最先交付；CONTRACTS §8 替代品 |
| 自寫 BM25／BM25F 有 bug | fixture 上與 stub 參考實作比對（stub 以極小手算案例驗證）、Pyserini 比對、`explain` 加總檢查 |
| Demo 即時 LLM 結果混入評估 | 獨立 demo 快取；評估路徑拒讀 |
| 交接產物（擴展檔、LLM 快取）未進版控，demo 與重現流程斷線 | D-05 決定交接方式（CONTRACTS §1.1） |
| 時程膨脹 | 必做優先；加分依上方順序，從尾端刪 |
