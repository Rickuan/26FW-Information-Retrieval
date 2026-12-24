"""測試 helper（T00-02、T00-03；CONTRACTS §1.2、§7）。

- fixture 路徑：`fixtures_dir()`、`fixture_path(...)`，根目錄取自 config `[paths] fixtures_dir`。
- fixture 讀取：`load_corpus()`、`load_queries()`、`load_qrels()`、`load_expansions(method)`。
- `EngineContract`：CONTRACTS §5 介面契約測試（mixin）。任何引擎只要寫一個子類別、實作
  `make_engine()`，就能跑同一組測試；結果會與 stub 參考實作逐一比對（誤差 ≤ `TOL`）。
  它繼承 `IndexContract`（analyze、docids、doc_vector、collection_stats），再加上 search 與 explain；
  只提供文件與統計、沒有 search／explain 的物件（例：`qe_ir.engine.index.Index`）只繼承 `IndexContract`：

      class RankContractTest(EngineContract, unittest.TestCase):
          def make_engine(self):
              return <正式引擎>（以 fixture corpus 與 config [rank] 建立）
"""

from __future__ import annotations

import json
import math
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from qe_ir.core import api
from qe_ir.core.config import CONFIG_PATH, load_config

TOL = 1e-6  # CONTRACTS §7：正式引擎與 stub 的分數誤差上限


# ---------- 路徑 ----------

@lru_cache(maxsize=1)
def _cfg():
    # 只讀 config.toml，不讀 config.local.toml：測試結果不受本機覆寫影響
    return load_config(CONFIG_PATH, None)


def test_config():
    """測試用設定（config.toml，不含本機覆寫）。"""
    return _cfg()


def fixtures_dir() -> Path:
    return _cfg().path("paths", "fixtures_dir")


def fixture_path(*parts: str) -> Path:
    """例：`fixture_path("processed", "corpus.jsonl")`。"""
    return fixtures_dir().joinpath(*parts)


# ---------- 讀取 ----------

def load_corpus(path: Path | None = None) -> list[dict[str, str]]:
    path = path or fixture_path("processed", "corpus.jsonl")
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_queries(path: Path | None = None) -> list[dict[str, str]]:
    """queries.tsv → [{"qid", "query", "query_class"}]（query_class 缺值為空字串）。"""
    path = path or fixture_path("processed", "queries.tsv")
    lines = path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    out = []
    for line in lines[1:]:
        cols = line.split("\t")
        cols += [""] * (len(header) - len(cols))
        out.append(dict(zip(header, cols)))
    return out


def load_qrels(path: Path | None = None) -> dict[str, dict[str, int]]:
    """qrels.tsv（TREC：`qid 0 docid grade`）→ qid → docid → grade。"""
    path = path or fixture_path("processed", "qrels.tsv")
    out: dict[str, dict[str, int]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        qid, _, docid, grade = line.split()
        out.setdefault(qid, {})[docid] = int(grade)
    return out


def load_expansions(method: str, path: Path | None = None) -> list[dict[str, Any]]:
    """`<fixtures>/expansions/{method}__fixture.jsonl`（CONTRACTS §3）。"""
    path = path or fixture_path("expansions", f"{method}__fixture.jsonl")
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def reference_engine():
    """stub 參考實作，建立在 fixture corpus 上（k1、b、欄位權重取自 config.toml）。"""
    return api.open_engine("stub", corpus_path=fixture_path("processed", "corpus.jsonl"), cfg=_cfg())


def fixture_weighted_queries() -> list[dict[str, float]]:
    """契約測試用的加權 query：fixture query 的原始 tf，以及三種假 expansion 的 orig 與 expansion。"""
    out = [dict(Counter(api.analyze(q["query"]))) for q in load_queries()]
    for method in ("rocchio", "rm3", "llm"):
        for rec in load_expansions(method):
            out += [rec["orig"], rec["expansion"]]
    return out


# ---------- 假 expansion 的重新產生（analyzer_ver 改變時，plans/T02-ranking.md §9） ----------

EXPANSION_METHODS = ("rocchio", "rm3", "llm")


def _normalized(weights: Counter[str] | dict[str, float]) -> dict[str, float]:
    """去掉 0、正規化為總和 1、6 位小數、依 key 排序（CONTRACTS §1.1、§3）。"""
    total = sum(weights.values())
    return {t: round(w / total, 6) for t, w in sorted(weights.items()) if w > 0}


def fixture_vocabulary() -> set[str]:
    """fixture 索引（contents）的詞彙表：真實 Rocchio／RM3 的擴展詞取自 doc_vector，必定在其中。"""
    return set(reference_engine().collection_stats("contents").df)


def regenerate_expansion(rec: dict[str, Any], vocab: set[str] | None = None) -> dict[str, Any]:
    """以目前的 `analyze()` 重算一筆假 expansion（`analyze()` 只作用在原始文字上，不重複呼叫）：

    - `orig`：`analyze(query)` 的 tf，正規化。
    - `expansion`：LLM 為 `analyze(raw)` 的 tf；Rocchio／RM3 的詞是索引詞，不經過 analyze，
      直接保留在 fixture 詞彙表中的詞（不在其中的丟掉），重新正規化；全部被丟掉時 raise。
    - `meta.analyzer_ver` 更新為目前版本；其餘欄位不變。
    """
    out = dict(rec)
    out["orig"] = _normalized(Counter(api.analyze(rec["query"])))
    if rec["method"] == "llm":
        expansion: Counter[str] | dict[str, float] = Counter(api.analyze(rec["raw"]))
    else:
        vocab = fixture_vocabulary() if vocab is None else vocab
        expansion = {t: w for t, w in rec["expansion"].items() if t in vocab}
        if not expansion:
            raise ValueError(f"{rec['method']} qid {rec['qid']} 的擴展詞都不在 fixture 詞彙表中，請手動改寫")
    out["expansion"] = _normalized(expansion)
    out["meta"] = {**rec["meta"], "analyzer_ver": api.analyzer_ver()}
    return out


def regenerate_fixture_expansions(write: bool = False) -> dict[str, list[dict[str, Any]]]:
    """重算三份 `<fixtures>/expansions/{method}__fixture.jsonl`；write=True 時覆寫檔案。

    重算是冪等的（Rocchio／RM3 的詞不再經過 analyze）：已是目前版本的檔案重算後不變，所以
    testing.test.py 以「重算結果 = 檔案內容」偵測 analyzer 改變後忘了重產。手動重產（在 term-project/ 下）：

        uv run python -c "import sys; sys.path.insert(0, 'src'); \\
            from qe_ir.core.testing import regenerate_fixture_expansions as r; r(write=True)"
    """
    vocab = fixture_vocabulary()
    out = {m: [regenerate_expansion(r, vocab) for r in load_expansions(m)] for m in EXPANSION_METHODS}
    if write:
        for method, recs in out.items():
            path = fixture_path("expansions", f"{method}__fixture.jsonl")
            path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
    return out


# ---------- CONTRACTS §5 介面契約測試 ----------

class IndexContract:
    """mixin：文件與統計的契約測試（analyze、docids、doc_vector、collection_stats）。

    子類別同時繼承 unittest.TestCase，並實作 make_engine()；回傳的物件只需要 analyzer_ver、docids、
    doc_vector、collection_stats。
    """

    def make_engine(self):  # pragma: no cover - 由子類別實作
        raise NotImplementedError

    def setUp(self) -> None:  # noqa: D401
        self.engine = self.make_engine()
        self.ref = reference_engine()
        self.corpus = {d["id"]: d for d in load_corpus()}

    # --- analyze ---

    def test_analyze_contract(self) -> None:
        toks = api.analyze("Red  Velvet SOFA, 65 ''")
        self.assertIsInstance(toks, list)
        self.assertTrue(all(isinstance(t, str) and t for t in toks))
        self.assertEqual(toks, api.analyze("Red  Velvet SOFA, 65 ''"))
        self.assertEqual(api.analyze(""), [])
        self.assertIsInstance(api.analyzer_ver(), str)
        self.assertEqual(self.engine.analyzer_ver, api.analyzer_ver())

    # --- doc_vector ---

    def test_docids_match_corpus(self) -> None:
        self.assertEqual(sorted(self.engine.docids()), sorted(self.corpus))

    def test_doc_vector_matches_analyze(self) -> None:
        for docid, doc in self.corpus.items():
            for f in api.ALL_FIELDS:
                with self.subTest(docid=docid, field=f):
                    self.assertEqual(self.engine.doc_vector(docid, f), dict(Counter(api.analyze(doc[f]))))

    def test_contents_is_sum_of_fields(self) -> None:
        for docid in self.corpus:
            total: Counter[str] = Counter()
            for f in api.FIELDS:
                total.update(self.engine.doc_vector(docid, f))
            self.assertEqual(self.engine.doc_vector(docid), dict(total))

    def test_doc_vector_errors(self) -> None:
        with self.assertRaises(KeyError):
            self.engine.doc_vector("no-such-doc")
        with self.assertRaises(ValueError):
            self.engine.doc_vector(next(iter(self.corpus)), "title")

    # --- collection_stats ---

    def test_collection_stats(self) -> None:
        for f in api.ALL_FIELDS:
            with self.subTest(field=f):
                st = self.engine.collection_stats(f)
                df: Counter[str] = Counter()
                cf: Counter[str] = Counter()
                for docid in self.corpus:
                    vec = self.engine.doc_vector(docid, f)
                    df.update(vec.keys())
                    cf.update(vec)
                self.assertEqual(st.field, f)
                self.assertEqual(st.num_docs, len(self.corpus))
                self.assertEqual(dict(st.df), dict(df))
                self.assertEqual(dict(st.cf), dict(cf))
                self.assertEqual(st.total_terms, sum(cf.values()))
                self.assertAlmostEqual(st.avg_len, st.total_terms / st.num_docs, delta=TOL)
                self.assertAlmostEqual(sum(st.lm(t) for t in cf), 1.0, delta=TOL)
                self.assertEqual(st.lm("no-such-term-xyz"), 0.0)



class EngineContract(IndexContract):
    """mixin：CONTRACTS §5 的完整契約測試 = `IndexContract` + search、search_text、explain。

    子類別同時繼承 unittest.TestCase，並實作 make_engine()。
    """

    def setUp(self) -> None:  # noqa: D401
        super().setUp()
        self.queries = fixture_weighted_queries()

    # --- search ---

    def _check_ranked(self, results, k: int) -> None:
        self.assertLessEqual(len(results), k)
        for docid, score in results:
            self.assertIsInstance(docid, str)
            self.assertIn(docid, self.corpus)
            self.assertIsInstance(score, float)
            self.assertGreater(score, 0.0)
        self.assertEqual(results, sorted(results, key=api.sort_key))
        self.assertEqual(len({d for d, _ in results}), len(results))

    def test_search_format_and_order(self) -> None:
        for model in api.MODELS:
            for q in self.queries:
                with self.subTest(model=model, query=q):
                    self._check_ranked(self.engine.search(q, model, k=1000), 1000)

    def test_search_matches_reference(self) -> None:
        """正式引擎的驗收（CONTRACTS §7）：每個 model 的分數都與 stub 一致（誤差 ≤ TOL）。"""
        for model in api.MODELS:
            for q in self.queries:
                with self.subTest(model=model, query=q):
                    got = dict(self.engine.search(q, model))
                    want = dict(self.ref.search(q, model))
                    self.assertEqual(set(got), set(want))
                    for docid, score in want.items():
                        self.assertAlmostEqual(got[docid], score, delta=TOL)

    def test_search_k_is_prefix(self) -> None:
        for model in api.MODELS:
            full = self.engine.search(self.queries[0], model)
            for k in (1, 2, 3):
                self.assertEqual(self.engine.search(self.queries[0], model, k=k), full[:k])

    def test_search_is_linear_in_query_weights(self) -> None:
        """score = Σ_t w_t · term_score：權重乘常數 → 分數乘常數；兩個 query 相加 → 分數相加。"""
        q1, q2 = {"red": 1.0}, {"sofa": 2.0}
        both = {"red": 1.0, "sofa": 2.0}
        for model in api.MODELS:
            with self.subTest(model=model):
                s1, s2, s12 = (dict(self.engine.search(q, model)) for q in (q1, q2, both))
                for docid in set(s1) | set(s2):
                    self.assertAlmostEqual(s12[docid], s1.get(docid, 0) + s2.get(docid, 0), delta=TOL)
                scaled = dict(self.engine.search({t: 3 * w for t, w in both.items()}, model))
                for docid, score in s12.items():
                    self.assertAlmostEqual(scaled[docid], 3 * score, delta=TOL)

    def test_search_ties_break_by_docid(self) -> None:
        # fixture 的 21 與 100 內容完全相同 → 同分，字串升冪 "100" < "21"
        for model in api.MODELS:
            with self.subTest(model=model):
                res = dict(self.engine.search({"pillow": 1.0}, model))
                self.assertAlmostEqual(res["21"], res["100"], delta=TOL)
                order = [d for d, _ in self.engine.search({"pillow": 1.0}, model)]
                self.assertLess(order.index("100"), order.index("21"))

    def test_search_edge_cases(self) -> None:
        for model in api.MODELS:
            with self.subTest(model=model):
                self.assertEqual(self.engine.search({}, model), [])
                self.assertEqual(self.engine.search({"no-such-term-xyz": 1.0}, model), [])
                self.assertEqual(self.engine.search({"red": 0.0}, model), [])
                self.assertEqual(self.engine.search({"red": 1.0, "zzz": 5.0}, model),
                                 self.engine.search({"red": 1.0}, model))
        with self.assertRaises(ValueError):
            self.engine.search({"red": 1.0}, "bm99")
        for bad in ({"red": -0.1}, {"red": math.nan}, {"red": math.inf}, {"": 1.0}):
            with self.assertRaises(ValueError):
                self.engine.search(bad, "bm25")
        for bad_k in (0, -1, 1.5):
            with self.assertRaises(ValueError):
                self.engine.search({"red": 1.0}, "bm25", k=bad_k)

    def test_search_is_deterministic(self) -> None:
        for model in api.MODELS:
            self.assertEqual(self.engine.search(self.queries[1], model),
                             self.engine.search(self.queries[1], model))

    # --- search_text ---

    def test_search_text_equals_search_on_tf(self) -> None:
        for model in api.MODELS:
            for q in load_queries():
                with self.subTest(model=model, query=q["query"]):
                    self.assertEqual(self.engine.search_text(q["query"], model, k=5),
                                     self.engine.search(dict(Counter(api.analyze(q["query"]))), model, k=5))

    # --- explain ---

    def test_explain_sums_to_search_score(self) -> None:
        for model in api.MODELS:
            for q in self.queries:
                for docid, score in self.engine.search(q, model):
                    with self.subTest(model=model, query=q, docid=docid):
                        ex = self.engine.explain(q, docid, model)
                        self.assertEqual((ex.docid, ex.model), (docid, model))
                        self.assertAlmostEqual(ex.score, score, delta=1e-9)
                        self.assertAlmostEqual(ex.total(), score, delta=1e-9)
                        for item in ex.items:
                            self.assertIn(item.term, q)
                            self.assertIn(item.field, api.ALL_FIELDS)
                            self.assertEqual(item.query_weight, q[item.term])

    def test_explain_fields_by_model(self) -> None:
        q = {"red": 1.0, "sofa": 1.0}
        for model, allowed in (("vsm", {"contents"}), ("bm25", {"contents"}),
                               ("bm25f_a", set(api.FIELDS)), ("bm25f_b", set(api.FIELDS))):
            ex = self.engine.explain(q, "3", model)
            self.assertTrue(ex.items)
            self.assertLessEqual({i.field for i in ex.items}, allowed)

    def test_explain_non_matching_doc(self) -> None:
        ex = self.engine.explain({"pillow": 1.0}, "3", "bm25")
        self.assertEqual(ex.score, 0.0)
        self.assertEqual(ex.items, ())
        with self.assertRaises(KeyError):
            self.engine.explain({"red": 1.0}, "no-such-doc", "bm25")

    # --- doc（顯示用原始欄位） ---

    def test_doc_matches_corpus(self) -> None:
        for docid, doc in self.corpus.items():
            with self.subTest(docid=docid):
                expected = {"id": docid, **{f: doc[f] for f in api.FIELDS}}
                self.assertEqual(self.engine.doc(docid), expected)

    def test_doc_returns_fresh_copy(self) -> None:
        docid = next(iter(self.corpus))
        self.engine.doc(docid)["name"] = "changed"
        self.assertEqual(self.engine.doc(docid)["name"], self.corpus[docid]["name"])

    def test_doc_unknown_docid(self) -> None:
        with self.assertRaises(KeyError):
            self.engine.doc("no-such-doc")
