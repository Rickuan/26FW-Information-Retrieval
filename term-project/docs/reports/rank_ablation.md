# 欄位消融（敏感度分析）

> 敏感度分析：不改變主表（CONTRACTS §6 固定值）。每列把一個欄位的權重設為 0，其餘權重不變。

## bm25f_a

| 移除欄位 | run | nDCG@10 | Δ | adj p | Recall@100 | Δ | adj p | MAP | Δ | adj p | judged@10 | Δ judged@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| （完整，baseline） | `wands__bm25f_a__none__w32211` | 0.7389 | — | — | 0.4002 | — | — | 0.6164 | — | — | 0.8423 | — |
| name | `wands__bm25f_a__none__w02211` | 0.6397 | -0.0992* | 1.11e-25 | 0.3247 | -0.0756* | 8.65e-28 | 0.4943 | -0.1222* | 5.67e-54 | 0.7479 | -0.0944 |
| class | `wands__bm25f_a__none__w30211` | 0.7377 | -0.0012 | 0.861 | 0.3984 | -0.0019* | 0.033 | 0.6133 | -0.0031* | 0.00115 | 0.8442 | +0.0019 |
| category | `wands__bm25f_a__none__w32011` | 0.7337 | -0.0052 | 0.375 | 0.3983 | -0.0020 | 0.554 | 0.6167 | +0.0003 | 0.905 | 0.8444 | +0.0021 |
| description | `wands__bm25f_a__none__w32201` | 0.7386 | -0.0003 | 0.958 | 0.4006 | +0.0003 | 1 | 0.6288 | +0.0124* | 0.000116 | 0.8619 | +0.0196 |
| features | `wands__bm25f_a__none__w32210` | 0.7433 | +0.0044 | 0.861 | 0.4013 | +0.0011 | 1 | 0.6300 | +0.0136* | 6.01e-08 | 0.8546 | +0.0123 |

## bm25f_b

| 移除欄位 | run | nDCG@10 | Δ | adj p | Recall@100 | Δ | adj p | MAP | Δ | adj p | judged@10 | Δ judged@10 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| （完整，baseline） | `wands__bm25f_b__none__w32211` | 0.7569 | — | — | 0.4002 | — | — | 0.6498 | — | — | 0.8902 | — |
| name | `wands__bm25f_b__none__w02211` | 0.6131 | -0.1438* | 9.36e-37 | 0.3104 | -0.0899* | 1.91e-34 | 0.4822 | -0.1676* | 1.25e-68 | 0.7423 | -0.1479 |
| class | `wands__bm25f_b__none__w30211` | 0.7577 | +0.0008 | 1 | 0.4045 | +0.0042 | 0.217 | 0.6559 | +0.0061 | 0.0534 | 0.8954 | +0.0052 |
| category | `wands__bm25f_b__none__w32011` | 0.7550 | -0.0019 | 1 | 0.4006 | +0.0004 | 0.859 | 0.6502 | +0.0003 | 0.897 | 0.8954 | +0.0052 |
| description | `wands__bm25f_b__none__w32201` | 0.7447 | -0.0121* | 0.0198 | 0.3978 | -0.0025 | 0.414 | 0.6482 | -0.0016 | 0.729 | 0.8912 | +0.0010 |
| features | `wands__bm25f_b__none__w32210` | 0.7484 | -0.0085 | 0.0891 | 0.3960 | -0.0042 | 0.157 | 0.6429 | -0.0069* | 0.000227 | 0.8865 | -0.0038 |

## 摘要

- bm25f_a：移除 `name` 時 nDCG@10 下降最多（-0.0992）。
- bm25f_b：移除 `name` 時 nDCG@10 下降最多（-0.1438）。

- n = 480 個 query；baseline 為同一 model 的完整版（欄位權重 name 3、class 2、category 2、description 1、features 1，CONTRACTS §6）。
- 檢定：ttest（配對）、α = 0.05、多重比較校正 holm，每個 model × 每個指標一個 family（m = 5）；`*` 表示 adj p < α。judged@10 只描述、不檢定。
- idf 一律取自 contents（D-13），contents 仍包含被移除的欄位；消融只改變 tf 的加權。
- `wands__bm25f_a__none__w32211`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_a__none__w02211`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_a__none__w30211`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_a__none__w32011`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_a__none__w32201`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_a__none__w32210`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_b__none__w32211`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_b__none__w02211`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_b__none__w30211`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_b__none__w32011`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_b__none__w32201`：`analyzer_ver` a2-e6fa669f1b33
- `wands__bm25f_b__none__w32210`：`analyzer_ver` a2-e6fa669f1b33
- 由 `uv run python src/main.py rank-report ablation` 產生，勿手改。
