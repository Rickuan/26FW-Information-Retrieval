# WANDS 資料

> 本檔由成員 A 維護（T01-01）。與實際資料不符時，依 [AGENTS.md](../AGENTS.md) 停下回報後再更新。

## 來源、授權與引用（T01-01 填寫）

| 項目 | 內容 |
|---|---|
| 來源 URL | github.com/wayfair/WANDS |
| 取得的 commit | （待填） |
| 取得日期 | （待填） |
| 授權條款 | （待填；依 LICENSE，D-08） |
| 引用格式 | （待填） |
| 本機路徑 | `data/raw/wands/` |

## 已由官方 README 確認

- 規模：42,994 個商品、480 個 query、233,448 筆標註。
- 三個檔案皆位於 repo 的 `dataset/` 資料夾：`product.csv`、`query.csv`、`label.csv`。
- `category_hierarchy` 以 `/` 分隔。
- `product_features` 為 attribute:value 組成的分隔字串。
- label ∈ {Exact, Partial, Irrelevant}。

## 預期欄位（待 T01-01 驗證）

| 檔案 | 預期欄位 |
|---|---|
| `product.csv` | product_id、product_name、product_class、category_hierarchy、product_description、product_features、rating_count、average_rating、review_count |
| `query.csv` | query_id、query、query_class |
| `label.csv` | id、query_id、product_id、label |

## 仍需由 T01-01 驗證

- 檔案分隔符號（推測為 tab，以 WANDS repo 的 `read_dataset.ipynb` 為準）
- 編碼
- `product_features` 的實際分隔字元
- 各欄位的空值情況
- LICENSE 條款（D-08）

## 備註

- 若 `query_class` 不存在，T07-02（B）的 query_class 特徵自動省略。
- 評論全文不在 WANDS 中。
- 欄位對應到 corpus 契約的方式見 [CONTRACTS §2](CONTRACTS.md#2-資料契約)。
