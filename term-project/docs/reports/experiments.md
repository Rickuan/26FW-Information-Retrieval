# 實驗登錄表

> 由 `uv run python src/main.py rank-report registry` 產生，**勿手改**（T04-02）。
> 目前 `analyzer_ver` `a2-e6fa669f1b33`；指標來源 `output/eval/metrics.csv`。
> git 欄的 `+` 表示產生 run 時工作目錄有未 commit 的變更。

| run | model | qe | variant | 建立時間 | git | analyzer_ver | 參數 | nDCG@10 | Recall@100 | MAP | judged@10 | 警示 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `wands__bm25__none__base` | bm25 | none | base | 2026-12-15T06:10:01+00:00 | fece174 | `a2-e6fa669f1b33` | k1=1.2 b=0.75 | 0.7092 | 0.3797 | 0.5740 | 0.8098 | — |
| `wands__bm25f_a__none__w32211` | bm25f_a | none | w32211 | 2026-12-15T06:10:03+00:00 | fece174 | `a2-e6fa669f1b33` | k1=1.2 b=0.75 w=3/2/2/1/1 | 0.7389 | 0.4003 | 0.6164 | 0.8423 | — |
| `wands__bm25f_b__none__w32211` | bm25f_b | none | w32211 | 2026-12-15T06:10:06+00:00 | fece174 | `a2-e6fa669f1b33` | k1=1.2 b=0.75 w=3/2/2/1/1 | 0.7569 | 0.4002 | 0.6498 | 0.8902 | — |
| `wands__vsm__none__base` | vsm | none | base | 2026-12-15T06:09:59+00:00 | fece174 | `a2-e6fa669f1b33` |  | 0.5713 | 0.3232 | 0.4762 | 0.7002 | — |

共 4 個 run，0 個有警示。
