| model | run | nDCG@10 | Δ | adj p | Recall@100 | Δ | adj p | MAP | Δ | adj p | judged@10 | Δ judged@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| bm25（baseline） | `wands__bm25__none__base` | 0.7092 | — | — | 0.3797 | — | — | 0.5740 | — | — | 0.8098 | — |
| vsm | `wands__vsm__none__base` | 0.5713 | -0.1378* | 2.46e-41 | 0.3232 | -0.0565* | 5.06e-28 | 0.4762 | -0.0979* | 3.36e-60 | 0.7002 | -0.1096 |
| bm25f_a | `wands__bm25f_a__none__w32211` | 0.7389 | +0.0297* | 5.61e-09 | 0.4002 | +0.0206* | 2.01e-17 | 0.6164 | +0.0424* | 3.16e-44 | 0.8423 | +0.0325 |
| bm25f_b | `wands__bm25f_b__none__w32211` | 0.7569 | +0.0477* | 3.7e-07 | 0.4002 | +0.0206* | 0.000187 | 0.6498 | +0.0758* | 6.08e-24 | 0.8902 | +0.0804 |

對照（condensed-list：移除未標註文件後重算，不檢定；結論以上表為準，偏差見附註）：

| model | condensed nDCG@10 | Δ |
|---|---|---|
| bm25 | 0.8355 | — |
| vsm | 0.7762 | -0.0593 |
| bm25f_a | 0.8482 | +0.0127 |
| bm25f_b | 0.8248 | -0.0106 |

- n = 480 個 query（沒有結果或沒有相關文件的 query 以 0 計入）；baseline `wands__bm25__none__base`。
- 檢定：ttest（配對）、α = 0.05、多重比較校正 holm，nDCG@10、Recall@100、MAP 各自一個 family；`*` 表示 adj p < α。judged@10 只描述、不檢定。
- 分級 nDCG@10；Recall@100、MAP 以 grade ≥ 1 為相關；MAP 為 map@1000。
- 未標註文件視為不相關（CONTRACTS §9-4）；各 model 的 judged@10 不同，見上表。
- condensed-list 移除未標註文件後重算，本身會偏向未標註文件較多的系統；它與標準評估的差異不能單獨歸因於標註池，只作對照。
- `wands__bm25__none__base`：`analyzer_ver` a2-e6fa669f1b33
- `wands__vsm__none__base`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_a__none__w32211`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_b__none__w32211`：`analyzer_ver` a2-e6fa669f1b33
- 由 `uv run python src/main.py rank-report models` 產生，勿手改。
