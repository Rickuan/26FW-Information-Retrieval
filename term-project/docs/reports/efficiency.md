# 效率（wands）

> 只在同一台機器上比較（D-06）。由 `uv run python src/main.py rank-report efficiency` 產生，勿手改。

## 機器

- CPU：13th Gen Intel(R) Core(TM) i5-13600K（20 個邏輯核心）；僅 CPU
- RAM：15.5 GiB
- Python 3.12.3、numpy 2.5.5；Linux-6.6.87.2-microsoft-standard-WSL2-x86_64-with-glibc2.39

## 索引

| 項目 | 值 |
|---|---|
| 文件數 | 42994 |
| 詞彙數 | 58387 |
| 索引大小（分欄位 + 串接 + forward，不含 Pyserini） | 163.298 MiB |
| 建索引時間（記憶體內，含 `analyze()`） | 18.15 s |
| 存檔 / 載入時間 | 0.15 s / 0.16 s |
| 建索引後 RSS 峰值 | 827 MiB |

## Query 延遲（480 個 query × 3 輪，暖機後；含斷詞，top-1000）

| model | p50 (ms) | p95 (ms) | mean (ms) | 暖機 (s) |
|---|---|---|---|---|
| vsm | 0.812 | 1.279 | 0.817 | 0.65 |
| bm25 | 0.828 | 1.358 | 0.842 | 0.59 |
| bm25f_a | 0.797 | 1.170 | 0.793 | 1.07 |
| bm25f_b | 0.788 | 1.140 | 0.821 | 0.93 |

- 暖機含第一次查詢時預先計算各 model 的 impact 陣列，以及一輪不計時的查詢。
- 單次量測；時間會受機器負載影響。
