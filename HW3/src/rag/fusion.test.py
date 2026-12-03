"""rag.fusion 的單元測試（規格 1.5-4；測試清單見 plans/.done.A5-lexical-fusion-retrieve.md 第 6 節、plans/A6-fusion-top1-guarantee.md 第 5 節）。

只用測試內自建的 Document，不依賴 fixtures 或全量產物。
執行（在 HW3/ 下）：uv run python src/rag/fusion.test.py
"""
import sys
import unittest
from pathlib import Path

# 直接執行時 sys.path[0] 是 HW3/src/rag/；改由 HW3/src 匯入，避免同一模組被載入兩份（規格 1.6-7）
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_core.documents import Document  # noqa: E402
from langchain_core.retrievers import BaseRetriever  # noqa: E402

from rag.fusion import HybridRetriever, rrf_fuse  # noqa: E402

K = 60
KEYS = {"docid", "trec_id", "url", "pid", "score", "rank", "sources"}


def doc(docid, pid=None, score=0.5, source="lexical", rank=1, text=None):
    pid = docid * 10 if pid is None else pid
    return Document(page_content=text or f"{source} passage {pid}", metadata={
        "docid": docid, "trec_id": f"trec-{docid}", "url": f"http://x/{docid}",
        "pid": pid, "score": score, "rank": rank, "sources": [source]})


def lex(*docids):
    return [doc(d, source="lexical", rank=i) for i, d in enumerate(docids, 1)]


def sem(*items):
    """items 為 docid 或 (docid, score)；語意的 pid = docid * 10 + 1，與詞彙那一路不同。"""
    out = []
    for i, it in enumerate(items, 1):
        d, s = it if isinstance(it, tuple) else (it, 0.9)
        out.append(doc(d, pid=d * 10 + 1, score=s, source="semantic", rank=i))
    return out


def ids(docs):
    return [d.metadata["docid"] for d in docs]


class FakeRetriever(BaseRetriever):
    docs: list[Document]

    def _get_relevant_documents(self, query, *, run_manager=None):
        return list(self.docs)


class ScoreTest(unittest.TestCase):
    def test_rrf_score_both_and_single(self):
        out = {d.metadata["docid"]: d for d in rrf_fuse(lex(1, 2, 3), sem(9, 8, 1), rrf_k=K)}
        self.assertAlmostEqual(out[1].metadata["score"], 1 / 61 + 1 / 63, places=15)
        self.assertAlmostEqual(out[2].metadata["score"], 1 / 62, places=15)
        self.assertAlmostEqual(out[8].metadata["score"], 1 / 62, places=15)
        self.assertIsInstance(out[1].metadata["score"], float)

    def test_rank_comes_from_list_position(self):
        bad = lex(5, 6)
        bad[0].metadata["rank"], bad[1].metadata["rank"] = 99, 1   # 錯誤的上游 rank 不影響結果
        out = rrf_fuse(bad, [], rrf_k=K)
        self.assertEqual(ids(out), [5, 6])
        self.assertAlmostEqual(out[0].metadata["score"], 1 / 61, places=15)

    def test_sorted_by_score_and_ranks_renumbered(self):
        out = rrf_fuse(lex(1, 2, 3, 4), sem(4, 3), rrf_k=K)
        scores = [d.metadata["score"] for d in out]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual([d.metadata["rank"] for d in out], list(range(1, len(out) + 1)))
        self.assertEqual(ids(out)[:2], [4, 3])    # 兩路都有的分數較高


class TieRuleTest(unittest.TestCase):
    def test_lexical_only_before_semantic_only(self):
        # 學號題的情況：兩路同名次 → 分數兩兩相同；詞彙那一路的 docid 刻意比較大
        out = rrf_fuse(lex(100, 200, 300), sem(1, 2, 3), rrf_k=K)
        self.assertEqual(ids(out), [100, 1, 200, 2, 300, 3])

    def test_both_before_lexical_only_before_semantic_only(self):
        # rrf_k=0 構造三篇精確同分（皆 1/3）：
        #   docid 10 兩路都在第 6 名：1/6 + 1/6；docid 50 只在詞彙第 3 名；docid 5 只在語意第 3 名
        lexical = lex(91, 92, 50, 93, 94, 10)
        semantic = sem(81, 82, 5, 83, 84, 10)
        out = rrf_fuse(lexical, semantic, rrf_k=0)
        tied = [d for d in out if d.metadata["docid"] in (5, 10, 50)]
        self.assertEqual(ids(tied), [10, 50, 5])     # 類別優先於 docid（docid 順序會是 5, 10, 50）
        self.assertEqual(ids(out)[:2], [91, 81])     # 1/1 同分：只有詞彙 > 只有語意

    def test_docid_ascending_within_same_category(self):
        # 同一路的名次不會相同，所以同類別同分只會出現在「兩路都有」：兩篇皆 1/61 + 1/62
        out = rrf_fuse(lex(20, 10), sem(10, 20), rrf_k=K)
        self.assertEqual(ids(out), [10, 20])

    def test_close_scores_not_tied(self):
        # docid 1 = 1/62 + 1/61，docid 2 = 1/61 + 1/63：差距很小但不是同分，不可退回 docid 規則
        out = rrf_fuse(lex(2, 1), sem(1, 3, 2), rrf_k=K)
        self.assertEqual(ids(out)[:2], [1, 2])
        out = rrf_fuse(lex(1, 2), sem(2, 3, 1), rrf_k=K)
        self.assertEqual(ids(out)[:2], [2, 1])


class ThresholdTest(unittest.TestCase):
    def test_filters_only_semantic_only_below_threshold(self):
        out = rrf_fuse(lex(1), sem((2, 0.29), (3, 0.30), (4, 0.50)), rrf_k=K, semantic_min_score=0.30)
        self.assertEqual(set(ids(out)), {1, 3, 4})   # 0.29 被擋；等於門檻保留

    def test_both_sources_not_affected(self):
        out = rrf_fuse(lex(1, 2), sem((2, 0.01), (5, 0.01)), rrf_k=K, semantic_min_score=0.30)
        self.assertEqual(ids(out), [2, 1])
        self.assertEqual(out[0].metadata["sources"], ["lexical", "semantic"])

    def test_filtering_keeps_semantic_ranks(self):
        out = rrf_fuse([], sem((1, 0.1), (2, 0.9)), rrf_k=K, semantic_min_score=0.30)
        self.assertEqual(ids(out), [2])
        self.assertAlmostEqual(out[0].metadata["score"], 1 / 62, places=15)   # 仍是語意第 2 名
        self.assertEqual(out[0].metadata["rank"], 1)

    def test_none_disables_threshold(self):
        out = rrf_fuse([], sem((1, 0.0)), rrf_k=K, semantic_min_score=None)
        self.assertEqual(ids(out), [1])


class PassageAndSourcesTest(unittest.TestCase):
    def test_passage_prefers_semantic(self):
        out = {d.metadata["docid"]: d for d in rrf_fuse(lex(1, 2), sem(1, 3), rrf_k=K)}
        self.assertEqual(out[1].metadata["pid"], 11)
        self.assertEqual(out[1].page_content, "semantic passage 11")
        self.assertEqual(out[2].metadata["pid"], 20)
        self.assertEqual(out[2].page_content, "lexical passage 20")
        self.assertEqual(out[3].metadata["pid"], 31)

    def test_sources(self):
        out = {d.metadata["docid"]: d.metadata["sources"]
               for d in rrf_fuse(lex(1, 2), sem(3, 1), rrf_k=K)}
        self.assertEqual(out, {1: ["lexical", "semantic"], 2: ["lexical"], 3: ["semantic"]})

    def test_metadata_keys_exact(self):
        for d in rrf_fuse(lex(1, 2), sem(1, 3), rrf_k=K):
            self.assertEqual(set(d.metadata), KEYS)
            self.assertEqual(d.metadata["trec_id"], f"trec-{d.metadata['docid']}")


class EdgeTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(rrf_fuse([], [], rrf_k=K), [])

    def test_one_side_empty_keeps_order(self):
        self.assertEqual(ids(rrf_fuse(lex(5, 3, 9), [], rrf_k=K)), [5, 3, 9])
        self.assertEqual(ids(rrf_fuse([], sem(5, 3, 9), rrf_k=K)), [5, 3, 9])

    def test_duplicate_docid_raises(self):
        with self.assertRaises(ValueError):
            rrf_fuse(lex(1, 1), [], rrf_k=K)
        with self.assertRaises(ValueError):
            rrf_fuse([], sem(2, 2), rrf_k=K)

    def test_invalid_rrf_k(self):
        for bad in [-1, 1.5, True, "60"]:
            with self.assertRaises(ValueError):
                rrf_fuse([], [], rrf_k=bad)


class HybridRetrieverTest(unittest.TestCase):
    def test_invoke_equals_rrf_fuse(self):
        L, S = lex(1, 2, 3), sem((3, 0.9), (4, 0.1), (5, 0.8))
        r = HybridRetriever(lexical=FakeRetriever(docs=L), semantic=FakeRetriever(docs=S),
                            rrf_k=K, semantic_min_score=0.30)
        got = r.invoke("q")
        want = rrf_fuse(L, S, rrf_k=K, semantic_min_score=0.30)
        self.assertEqual([(d.page_content, d.metadata) for d in got],
                         [(d.page_content, d.metadata) for d in want])
        self.assertNotIn(4, ids(got))

    def test_from_config(self):
        cfg = {"retrieval": {"rrf_k": 60, "semantic_min_score": 0.3}}
        r = HybridRetriever.from_config(FakeRetriever(docs=[]), FakeRetriever(docs=[]), cfg)
        self.assertEqual((r.rrf_k, r.semantic_min_score), (60, 0.3))


def dump(docs):
    return [(d.page_content, d.metadata) for d in docs]


class GuaranteeTest(unittest.TestCase):
    """每一路第 1 名保證（A6；plans/A6-fusion-top1-guarantee.md 第 3、5 節）。

    情境：docid 11–14 兩路都有（RRF ≥ 2/65），只在一路第 1 名的文件只有 1/61，合併後排在它們之後。
    """

    def test_none_equals_default(self):
        L, S = lex(1, 11, 12, 13, 14), sem(2, 11, 12, 13, 14)
        self.assertEqual(dump(rrf_fuse(L, S, rrf_k=K, guarantee_k=None)), dump(rrf_fuse(L, S, rrf_k=K)))

    def test_semantic_only_top1_replaces_kth(self):
        # f07 情境：語意第 1 名（2）只在語意那一路
        L, S = lex(11, 12, 13, 14), sem(2, 11, 12, 13, 14)
        self.assertEqual(ids(rrf_fuse(L, S, rrf_k=K))[:4], [11, 12, 13, 14])
        self.assertEqual(ids(rrf_fuse(L, S, rrf_k=K, guarantee_k=3)), [11, 12, 2, 13, 14])

    def test_lexical_only_top1_replaces_kth(self):
        # f05 情境：詞彙第 1 名（1）只在詞彙那一路
        L, S = lex(1, 11, 12, 13, 14), sem(11, 12, 13, 14)
        self.assertEqual(ids(rrf_fuse(L, S, rrf_k=K, guarantee_k=3)), [11, 12, 1, 13, 14])

    def test_both_replace_last_two_in_merged_order(self):
        L, S = lex(1, 11, 12, 13, 14), sem(2, 11, 12, 13, 14)
        self.assertEqual(ids(rrf_fuse(L, S, rrf_k=K))[:6], [11, 12, 13, 14, 1, 2])
        # 取代第 2、3 名；1、2 依原合併順序（同分：只有詞彙 > 只有語意）；被擠出的 12、13 依原順序接在後面
        self.assertEqual(ids(rrf_fuse(L, S, rrf_k=K, guarantee_k=3)), [11, 1, 2, 12, 13, 14])
        self.assertEqual(ids(rrf_fuse(L, S, rrf_k=K, guarantee_k=4)), [11, 12, 1, 2, 13, 14])

    def test_no_change_when_same_doc_or_already_in_top_k(self):
        same = (lex(1, 2, 3, 4), sem(1, 3, 2, 4))                # L1 = S1
        inside = (lex(1, 2, 3, 4, 5), sem(2, 1, 3, 4, 5))        # 兩篇都已在前 3
        for L, S in (same, inside):
            self.assertEqual(dump(rrf_fuse(L, S, rrf_k=K, guarantee_k=3)), dump(rrf_fuse(L, S, rrf_k=K)))

    def test_semantic_top1_after_threshold(self):
        # 語意第 1 名（3）被門檻擋下 → S1 = 下一篇通過過濾的 4
        L, S = lex(11, 12, 13, 14), sem((3, 0.1), (4, 0.5), 11, 12, 13, 14)
        out = ids(rrf_fuse(L, S, rrf_k=K, semantic_min_score=0.30, guarantee_k=3))
        self.assertEqual(out, [11, 12, 4, 13, 14])
        # S1 也可以是分數低於門檻、但兩路都有的文件（12，語意第 2 名、詞彙第 10 名）
        L = lex(11, 21, 22, 23, 31, 32, 33, 34, 35, 12)
        S = sem((3, 0.1), (12, 0.05), 21, 22, 23)
        plain = ids(rrf_fuse(L, S, rrf_k=K, semantic_min_score=0.30))
        self.assertEqual(plain[:3], [21, 22, 23])
        out = ids(rrf_fuse(L, S, rrf_k=K, semantic_min_score=0.30, guarantee_k=3))
        self.assertEqual(out[:3], [21, 12, 11])
        self.assertNotIn(3, out)

    def test_semantic_all_filtered_only_lexical_guaranteed(self):
        L, S = lex(11, 21, 22, 23), sem((3, 0.1), (4, 0.2))
        self.assertEqual(dump(rrf_fuse(L, S, rrf_k=K, semantic_min_score=0.30, guarantee_k=3)),
                         dump(rrf_fuse(L, S, rrf_k=K, semantic_min_score=0.30)))

    def test_not_applied_when_k_below_3(self):
        L, S = lex(1, 11, 12, 13, 14), sem(2, 11, 12, 13, 14)
        plain = dump(rrf_fuse(L, S, rrf_k=K))
        for k in (1, 2):   # k = 2 若套用會擠掉合併第 1 名（兩路的共識）
            self.assertEqual(dump(rrf_fuse(L, S, rrf_k=K, guarantee_k=k)), plain)
        self.assertNotEqual(dump(rrf_fuse(L, S, rrf_k=K, guarantee_k=3)), plain)

    def test_invalid_or_large_guarantee_k(self):
        L, S = lex(1, 11, 12), sem(2, 11, 12)
        for bad in [0, -1, True, 1.5, "3"]:
            with self.assertRaises(ValueError):
                rrf_fuse(L, S, rrf_k=K, guarantee_k=bad)
        self.assertEqual(dump(rrf_fuse(L, S, rrf_k=K, guarantee_k=100)), dump(rrf_fuse(L, S, rrf_k=K)))

    def test_metadata_scores_are_original_rrf(self):
        out = rrf_fuse(lex(11, 12, 13, 14), sem(2, 11, 12, 13, 14), rrf_k=K, guarantee_k=3)
        by = {d.metadata["docid"]: d for d in out}
        self.assertAlmostEqual(by[2].metadata["score"], 1 / 61, places=15)
        self.assertAlmostEqual(by[13].metadata["score"], 1 / 63 + 1 / 64, places=15)
        self.assertIsInstance(by[2].metadata["score"], float)
        # 名次由合併規則決定：第 3 名（保證進入）分數低於第 4 名（被擠出）
        self.assertLess(out[2].metadata["score"], out[3].metadata["score"])
        self.assertEqual([d.metadata["rank"] for d in out], list(range(1, len(out) + 1)))
        self.assertEqual(len(set(ids(out))), len(out))
        for d in out:
            self.assertEqual(set(d.metadata), KEYS)

    def test_hybrid_retriever_config_and_invoke(self):
        base = {"rrf_k": 60, "semantic_min_score": 0.3, "k_final": 5}
        empty = (FakeRetriever(docs=[]), FakeRetriever(docs=[]))
        r = HybridRetriever.from_config(*empty, {"retrieval": {**base, "guarantee_top1": True}})
        self.assertEqual(r.guarantee_k, 5)
        r = HybridRetriever.from_config(*empty, {"retrieval": {**base, "guarantee_top1": False}})
        self.assertIsNone(r.guarantee_k)
        with self.assertRaises(ValueError):
            HybridRetriever.from_config(*empty, {"retrieval": {**base, "guarantee_top1": "yes"}})
        L, S = lex(11, 12, 13, 14), sem(2, 11, 12, 13, 14)
        r = HybridRetriever(lexical=FakeRetriever(docs=L), semantic=FakeRetriever(docs=S),
                            rrf_k=K, semantic_min_score=0.30, guarantee_k=3)
        self.assertEqual(dump(r.invoke("q")),
                         dump(rrf_fuse(L, S, rrf_k=K, semantic_min_score=0.30, guarantee_k=3)))


if __name__ == "__main__":
    unittest.main()
