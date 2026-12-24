# 共同 Task

> 由成員 A、成員 B 共同完成。依賴寫成 `T04-01（A）`、`T06-04（B）`。所有 task 另須符合 [AGENTS.md](../../AGENTS.md) 的全域 DoD。狀態：✅ 完成／⏳ 未完成，附 DECISIONS 編號或報告。

## 必做

| ID | 狀態 | 任務 | 依賴 | DoD |
|---|---|---|---|---|
| T08-01 | ⏳（報告格式待 D-07） | 報告骨架 + 限制與威脅段落 | T06-02（B）、T02-06（A） | 各節依下方對應表建立標題與待填摘要；限制段涵蓋 LLM 洩漏、未標註文件、無獨立 test、Pyserini 差異，且與實際做法一致 |
| T08-02 | ✅（D-42；[README「重現」](../../README.md#重現reproduce)；[T08 計畫](../../plans/.done.T08-results.md)）。**例外**：DoD「交接產物的取得方式依 D-05」待 D-05 定案；目前 `reproduce` 需要手動把 LLM 正式快取放到 `[qe] llm_cache_dir` | 重現流程 `reproduce` 子命令（自正式快取重跑至結果）+ README；`src/qe_ir/experiments/reproduce.py` 由 A 撰寫，B 提供自己模組的公開函式並 review | T00-01（A）+ 全部必做 task；D-05 | 乾淨環境下 `uv run python src/main.py reproduce` 可重現主表；流程不讀 demo 快取；交接產物的取得方式依 D-05 |
| T08-03 | ✅（D-41；[results](../reports/results.md)，`rank-report results` 重生） | 結果合成總表（J3：排序模型 + QE 方法 + 顯著性） | T06-04（B）、T04-01（A） | 單一總表可由指令重生 |
| T08-04 | ⏳ | 簡報 | T08-01 | 依課程要求；含 demo 展示 |

## 加分

無；報告章節依各成員完成的加分項增補（見下表「加分」列）。

## 報告章節與 task 對應

| 章節 | 內容 | 資料來源 task |
|---|---|---|
| 1 緒論 | 動機、RQ | [OVERVIEW](../OVERVIEW.md) |
| 2 相關工作 | Rocchio、RM3、LLM QE（query2doc／HyDE 類）、BM25F | 文獻閱讀 |
| 3 方法 | `analyze()`、索引、VSM／BM25／BM25F-a／BM25F-b、Rocchio、RM3、LLM QE、composer | T02-01～T02-05（A）、T05-01～T05-07（B） |
| 4 實驗設定 | 資料集、評估協議、固定參數、Pyserini 驗證 | T01-01～T01-04（A）、T02-06（A）、[CONTRACTS §6、§10](CONTRACTS.md) |
| 5 結果 | 排序模型主表、QE 主表、顯著性、judged@10 | T04-01（A）、T06-02～T06-04（B）、T08-03 |
| 6 分析 | 贏/輸/平、分組、案例 | T07-01～T07-03（B） |
| 7 加分實驗 | condensed-list、命中率、選擇性擴展、欄位／stemming 消融、效率、5-fold CV、敏感度 | T06-05、T07-05～T07-07、T05-09～T05-15（B）；T04-03～T04-08（A） |
| 8 Demo | 介面與展示案例 | T03-01～T03-06（A） |
| 9 限制與威脅 | LLM 洩漏、未標註、無獨立 test、Pyserini 差異 | T08-01 |
| 10 結論與未來工作 | 含 OVERVIEW 非目標中列出的未來工作 | [OVERVIEW](../OVERVIEW.md) |
