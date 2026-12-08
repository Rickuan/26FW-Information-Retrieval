# HW3 報告筆記（一頁說明的素材）

> 用途：整理可寫進一頁說明文件的素材，每條附依據（`plans/` 下的檔案與章節）。之後每次有新的決定或發現，都在同一輪更新本檔。

## 主要特色

- **Hybrid 檢索：RRF 合併 + 語意門檻過濾**。詞彙那一路（HW2 的 VSM ltc.ltc）與語意那一路（embeddinggemma + FAISS cosine）各取 20 篇，以 RRF（`rrf_k = 60`）依文件合併；只出現在語意那一路、且 cosine < 0.30 的文件不納入。門檻讓學號題 References 的語意雜訊從 2–3 篇降到 0 篇。
  依據：`plans/hybrid_rag_plan.md` 1.3、第 2 節；`plans/.done.A5-lexical-fusion-retrieve.md` 第 9、10、11 節。
- **每一路的第 1 名保證進入前 k（A6）**。RRF 的結構問題：兩路都列入的文件總分至少 1/80 + 1/80 = 0.0250，一定贏過只被一路排第 1 的文件（1/61 ≈ 0.0164）。f07（paraphrase）的 gold 是語意第 1，但同站 14 頁兩路都有，hybrid 掉到第 15 名，回答 I don't know。規則：詞彙第 1 名與語意那一路過濾後的最高名次文件若不在前 k，就取代前 k 中名次最低的其他文件；只在 k ≥ 3 時套用（k = 2 會擠掉代表兩路共識的合併第 1 名）。實測（全量 eval）：f07 進入第 5 名並答對（「24th October, 1994」）；hybrid Hit@5 全部 0.800 → 0.900、fact 0.750 → 0.875、fact-paraphrase 0.750 → 1.000；生成 7/10 → 8/10，原本答對的題目都沒變差；學號題仍為 3 篇 gold、0 篇雜訊；fact 前 5 雜訊 33 → 32。名次由合併規則決定，score 為原始 RRF 分數，因此相鄰名次的分數可能不是遞減。
  依據：`plans/.done.A6-fusion-top1-guarantee.md` 第 1–3、7 節與第 8 節的結果；`plans/hybrid_rag_plan.md` 第 2 節。
- **有 RAG 與無 RAG 的對照：0/10 vs 8/10**（A6 之前為 7/10）。qwen3:8b 無 RAG 時 10 題全錯（fact 8 題都捏造具體答案，學號題 t01 把學號當成除法算式、t02 只回答這是一個整數），A6 前後的無 RAG 回答逐字相同；hybrid RAG 答對 8 題且引用正確；答錯的 2 題（f04、f08）都是 prompt 中沒有答案，沒有捏造。正式結果見 run `20261204-1401-final`（commit `e5f9bfa`），與 A6 驗證時的結果（run `20261203-1412-a6`）完全相同。
  依據：`plans/.done.A6-fusion-top1-guarantee.md` 第 2 節（C2 第一次分析的摘要）、第 8 節的結果；`output/runs/20261204-1401-final/compare.md`、`analysis.md`（不進版控）。
- **可續跑的建置流程**。`main.py build` 依序執行 index → norms → docstore → embed → vectorstore，已完成的階段自動略過；全量建置約 46 分鐘（123,251 段），embedding 每批寫 checkpoint，中斷後從斷點續跑；以 `--limit 200` 實測兩次中斷再續跑，`index.faiss` 與一次跑完逐位元組相同；設定不一致時列出差異並要求 `--force`。
  依據：`plans/hybrid_rag_plan.md` 第 2 節；`plans/.done.A4-build.md` 第 11 節（V3、V4）。
- **hwlib 與 HW2 逐位元組等價**。HW3 的詞彙檢索沿用 HW2 程式（複製為 `hwlib`、改為相對匯入）；全量重建的 `lexicon.tsv`、`postings.bin`、`doc_map.json`、`doc_norms.bin` 與 HW2 的索引逐位元組相同，三個查詢的前 10 名 docid 與分數也逐筆相同。
  依據：`plans/.done.A1-hwlib-config-bridge.md` 驗證 4、5；`plans/.done.VERIFY-log.md` VERIFY-10。

## 遇到的困難與解法

- **charset-normalizer 版本改變索引內容**。它是 bs4 編碼偵測的間接依賴；自動解析出的 3.5.3 讓 29 篇文件解碼不同（vocab +241、tokens +451），索引與 HW2 不再相同。解法：在 `pyproject.toml` 鎖定 `charset-normalizer==3.5.2`。
  依據：`plans/.done.VERIFY-log.md` VERIFY-14；`plans/.done.A1-hwlib-config-bridge.md` D2；`plans/hybrid_rag_plan.md` 1.1。
- **`DistanceStrategy` 的匯入陷阱**。從 `langchain_community.vectorstores` 匯入會拿到 kinetica 的同名 enum，FAISS 會靜默建成 L2 索引；`load_local` 也不保存距離設定。解法：從 `.vectorstores.utils` 匯入、載入時再傳一次，並檢查索引型別為 `IndexFlatIP`。
  依據：`plans/.done.VERIFY-log.md` VERIFY-12；`plans/hybrid_rag_plan.md` 第 4 節。
- **RRF 同分問題**。單一路的名次互不相同，但不同路的文件常同分（例如詞彙第 3 與語意第 3），原本依 docid 決定順序，學號題曾因此漏掉 1 篇 gold。解法：同分時「兩路都有 > 只有詞彙 > 只有語意 > docid」，並以 `Fraction` 精確比較分數。
  依據：`plans/.done.A5-lexical-fusion-retrieve.md` 第 3、9、10 節。
- **純數字 token 在語意檢索失效**。學號（如 115598067）對 embedding 沒有語意，語意那一路回傳的都是無關文件（最高 cosine 約 0.28），t01 的 gold 不在語意前 20 名。解法：靠詞彙那一路命中，並以語意門檻 0.30 擋下這些雜訊；門檻介於學號題雜訊（≤ 0.28）與語意獨有 gold（≥ 0.44）之間。
  依據：`plans/.done.A5-lexical-fusion-retrieve.md` 第 9、10 節；`plans/.done.A6-fusion-top1-guarantee.md` 第 2 節（t01、t02 的語意第 1 名分數）。
- **只被單一路徑找到的 gold 被壓低**。見特色「每一路的第 1 名保證」（已實作，f07 救回）。比較過的替代做法都無效：加權 RRF 只改變單一路文件之間的順序，k_final = 8 沒有新增 gold、fact 雜訊 33 → 57 篇，提高語意門檻無法區分 gold 與雜訊。
  依據：`plans/.done.A6-fusion-top1-guarantee.md` 第 1 節。

## 已知限制

- **f04：答案在相鄰的 passage**。兩路都選了部落格首段（pid 55045），答案「OG of 1.033」在下一段 55046；改變「選哪一路的 passage」或「兩段都放」都救不回，只有 1 題證據，沒有重切 passage（全量重建約 46 分鐘）。
  依據：`plans/.done.A6-fusion-top1-guarantee.md` 第 9 節。
- **f08：短問句兩路都找不到**。「Which company is David Keats from?」的 gold 只在詞彙第 7、不在語意前 20 名；不是任何一路的第 1 名，保證規則也救不回，hybrid 回答 I don't know。
  依據：`plans/.done.A6-fusion-top1-guarantee.md` 第 2 節。
- testset 只有 8 題 fact，每題占 12.5%，結論樣本小；passage 規則 (ii) 的收益在目前 testset 中量不到。
  依據：`plans/.done.A6-fusion-top1-guarantee.md` 第 9 節。
