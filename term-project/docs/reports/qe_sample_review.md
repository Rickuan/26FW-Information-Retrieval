# LLM Query Expansion 20 筆人工抽樣報告（T05-07）

- **擴展檔**：`output/expansions/llm__gemini-3.5-flash-lite__v1.jsonl`（480 筆，686,602 bytes）
- **模型 / Prompt**：`gemini-3.5-flash-lite` / `src/prompts/v1_qe_expand.txt`（`temperature=0.0`，`keywords_weight=0.6`）
- **生成結果**：`480/480` 成功（`failed=0`，耗時 `41m58s`），`empty_expansion=0`，權重總和誤差 `> 1e-4` 為 `0` 筆
- **JSON 格式稽核**：`479/480` 為標準合法 JSON；僅 1 筆（`qid=105`，`outdoor movie screen`）在 `keywords` 陣列中出現未加引號的字元 `s,`，由 `parse_llm_raw` fallback 正常解析（產出 37 個有效詞且權重正規化為 1.0）
- **抽樣方式**：固定 `random.Random(42)`（與 `config.toml` `[output].seed` 一致）從 480 筆中隨機抽取 20 筆

## 抽樣統計摘要

| 檢查面向 | 數量 / 20 | 說明 |
|---|---|---|
| 整體品質良好（高度相關、無明顯問題） | 18 / 20 | 同義詞、材質、用途與 `pseudo_doc` 皆符合電商商品搜尋語境 |
| 明顯離題／跨領域歧義（Off-topic） | 1 / 20 | `qid=352`（`amarillo`）誤擴展成黃色靴子（服飾鞋類，非家具家飾） |
| 領域不符（非電商語義，原 query 無解） | 1 / 20 | `qid=383`（`minnestrista`）擴展為博物館／地方史詞彙；此 query 在 WANDS corpus 本身即無結果 |
| 嚴重幻覺（虛構品牌／型號） | 0 / 20 | 未出現捏造品牌名或商品型號 |
| 疑似複述 WANDS 商品名（Leakage） | 0 / 20 | 品牌／系列名 query 均僅擴展通用類目與屬性，未見複述特定商品標題 |

## 逐筆抽樣檢視（seed = 42, n = 20）

| # | qid | Query | 擴展詞數 | 幻覺 | 複述商品名 | 離題 | 評註 |
|---|---|---|---:|:---:|:---:|:---:|---|
| 1 | `332` | `attleboro drum coffee table` | 31 | 否 | 否 | 否 | 準確聚焦 round / drum / cylindrical coffee table |
| 2 | `57` | `jordanna solid wood rocking` | 35 | 否 | 否 | 否 | 正確補出 rocking chair / glider / hardwood |
| 3 | `12` | `large spoon and fork wall decor` | 32 | 否 | 否 | 否 | 涵蓋 kitchen wall art、oversized cutlery、farmhouse |
| 4 | `385` | `mom urn` | 26 | 否 | 否 | 否 | 準確對應 cremation / memorial urn |
| 5 | `140` | `wire basket with dividers` | 32 | 否 | 否 | 否 | 涵蓋 metal storage bin、compartment、partitioned |
| 6 | `125` | `boho bed frame` | 40 | 否 | 否 | 否 | 補出 bohemian、rattan、platform bed 等風格材質詞 |
| 7 | `114` | `geralyn upholstered storage platform bed` | 32 | 否 | 否 | 否 | 準確補出 tufted、hydraulic/drawer storage、slats |
| 8 | `71` | `infant girl crib bedding` | 33 | 否 | 否 | 否 | 涵蓋 baby girl nursery、fitted sheet、quilt、skirt |
| 9 | `383` | `minnestrista` | 24 | 否 | 否 | ⚠️ | 擴展為博物館／文化中心詞彙，非家飾電商語境（corpus 原無結果） |
| 10 | `52` | `westling coffee table` | 29 | 否 | 否 | 否 | 穩定擴展為通用客廳茶幾詞彙，未洩漏系列名 |
| 11 | `352` | `amarillo` | 28 | 否 | 否 | ✅ | 誤判為黃色靴子（yellow nubuck leather boots），跨領域歧義 |
| 12 | `463` | `bistro sets patio` | 34 | 否 | 否 | 否 | 準確對應 outdoor dining、balcony、weather resistant |
| 13 | `283` | `gaia driftwood table` | 32 | 否 | 否 | 否 | 補出 rustic / coastal / natural wood accent table |
| 14 | `44` | `chrome shower head and valve` | 33 | 否 | 否 | 否 | 準確涵蓋 shower trim kit、pressure balancing、bath hardware |
| 15 | `307` | `real touch roses floral arrangements in glass vase` | 31 | 否 | 否 | 否 | 正確辨識為人造花（artificial / silk / faux roses） |
| 16 | `220` | `sheets for twinxl` | 32 | 否 | 否 | 否 | 涵蓋 twin xl、dorm bedding、extra long、deep pocket |
| 17 | `16` | `blk 18x18 seat cushions` | 36 | 否 | 否 | 否 | 成功還原縮寫 `blk` → `black` 與 `18x18` → `18 by 18` |
| 18 | `15` | `black 5 drawer dresser by guilford` | 36 | 否 | 否 | 否 | 準確補出 five drawer chest、bureau、clothing storage |
| 19 | `47` | `porcelain loaf pan` | 33 | 否 | 否 | 否 | 補出 ceramic bread pan、oven safe bakeware |
| 20 | `111` | `delta trinsic` | 34 | 否 | 否 | 否 | 正確識別品牌系列為龍頭／衛浴五金（faucet / plumbing fixture） |

## 觀察與結論（供最終報告引用）

1. **格式穩定度高**：`gemini-3.5-flash-lite` 在 `temperature=0.0` 下有 **99.8%（479/480）** 產出標準 JSON，無任何空擴展；唯一的語法雜訊（`qid=105`）已被 fallback 解析妥善吸收。
2. **電商縮寫與品牌系列理解力佳**：如 `blk` → `black`（`qid=16`）、`delta trinsic` → 水龍頭系列（`qid=111`）、`real touch roses` → 人造絲花（`qid=307`），展現出傳統詞法 PRF（Rocchio / RM3）較難捕捉的語義能力。
3. **短詞／無脈絡 query 的跨領域歧義風險**：當 query 只有單一非家具字詞（如 `amarillo`、`minnestrista`）且 prompt 未限定「家居電商」領域時，模型可能往其他領域（靴子、博物館）偏移；這是後續報告錯誤分析值得探討的案例。
4. **資料洩漏聲明**：20 筆抽樣中未見直接複述 WANDS 商品標題的情況，但因預訓練語料可能包含公開電商文字，報告仍依 `CONTRACTS §9-6` 保留相關聲明。
