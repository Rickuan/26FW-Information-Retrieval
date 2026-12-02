"""`rag/evaluate.py` 單元測試（不依賴 fixtures 或 Ollama）。"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
from langchain_core.documents import Document
from rag.config import BuildNotDoneError
from rag.evaluate import load_testset


def _doc(docid: int, score: float, source: str) -> Document:
    return Document(
        page_content=f"passage {docid}",
        metadata={
            "docid": docid,
            "trec_id": f"clueweb09-en0000-04-{docid:05d}",
            "url": f"http://example.com/{docid}",
            "pid": docid,
            "score": score,
            "rank": 1,
            "sources": [source],
        },
    )


class EvaluateTest(unittest.TestCase):
    def _write_testset(self, path: Path, rows: list[dict]) -> None:
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def _run_eval(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main.main(["eval", *argv])
        return rc, out.getvalue(), err.getvalue()

    def test_load_testset_limit_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "testset.jsonl"
            self._write_testset(p, [
                {"id": "f1", "type": "fact", "query": "q1", "gold_docids": [10, 500], "answer": "a1", "paraphrase": False},
                {"id": "f2", "type": "fact", "query": "q2", "gold_docids": [300], "answer": "a2", "paraphrase": True},
            ])
            items, skipped = load_testset(p, limit=200)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["gold_docids"], [10])
            self.assertEqual(skipped, 1)

            bad = Path(td) / "bad.jsonl"
            bad.write_text("{not json}\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_testset(bad)

            with self.assertRaises(FileNotFoundError):
                load_testset(Path(td) / "missing.jsonl")

    def test_build_not_done_and_unexpected_error(self) -> None:
        with patch("rag.evaluate.require_build_done", side_effect=BuildNotDoneError("not built")):
            rc, _, err = self._run_eval([])
        self.assertEqual(rc, 1)
        self.assertIn("前置檢查失敗", err)

        with patch("rag.evaluate.require_build_done", side_effect=RuntimeError("boom")):
            rc2, _, err2 = self._run_eval([])
        self.assertEqual(rc2, 1)
        self.assertNotIn("Traceback", err2)
        self.assertIn("評估失敗", err2)

    def test_retrieval_eval_groups_and_threshold_warning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            testset = root / "testset.jsonl"
            out_dir = root / "output"
            self._write_testset(testset, [
                {"id": "f1", "type": "fact", "query": "q_para", "gold_docids": [50], "answer": "a1", "paraphrase": True},
                {"id": "t1", "type": "token", "query": "115598", "gold_docids": [19], "answer": "a2", "paraphrase": False},
            ])

            def fake_retrieve(query: str, k: int | None = None, mode: str = "hybrid") -> list[Document]:
                if query == "q_para":
                    if mode == "lexical":
                        return [_doc(99, 0.5, "lexical")]
                    if mode == "semantic":
                        return [_doc(50, 0.25, "semantic")]   # < 0.30 -> triggers warning
                    return [_doc(50, 0.016, "semantic")]
                if mode == "semantic":
                    return [_doc(88, 0.20, "semantic")]
                return [_doc(19, 0.016, "lexical")]

            fake_paths = {"build_meta": root / "build_meta.json", "output_dir": out_dir}
            with patch("rag.evaluate.TESTSET_PATH", testset), \
                 patch("rag.evaluate.paths", return_value=fake_paths), \
                 patch("rag.evaluate.require_build_done", return_value={"status": "done", "limit": None}), \
                 patch("rag.evaluate.retrieve", side_effect=fake_retrieve):
                rc, _, err = self._run_eval(["--skip-llm"])

            self.assertEqual(rc, 0)
            self.assertIn("警告：共有 1 筆語意獨有 gold 分數低於 semantic_min_score=0.30", err)
            self.assertTrue((out_dir / "retrieval_eval.md").is_file())
            self.assertFalse((out_dir / "compare.md").exists())
            md = (out_dir / "retrieval_eval.md").read_text(encoding="utf-8")
            self.assertIn("fact (paraphrase)", md)
            self.assertIn("| token | 1 | lexical | 1.000 | 1.000 | 1.000 |", md)
            self.assertIn("⚠️ < 0.30（建議調降）", md)

    def test_compare_and_no_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            testset = root / "testset.jsonl"
            out_dir = root / "output"
            self._write_testset(testset, [
                {"id": "t1", "type": "token", "query": "115598", "gold_docids": [19], "answer": "ans", "paraphrase": False},
            ])
            plain_chain = MagicMock()
            plain_chain.invoke.return_value = "plain ans"
            rag_chain = MagicMock()
            rag_chain.invoke.return_value = "rag ans [clueweb09-en0000-04-00019]"

            fake_paths = {"build_meta": root / "build_meta.json", "output_dir": out_dir}
            with patch("rag.evaluate.TESTSET_PATH", testset), \
                 patch("rag.evaluate.paths", return_value=fake_paths), \
                 patch("rag.evaluate.require_build_done", return_value={"status": "done", "limit": 200}), \
                 patch("rag.evaluate.retrieve", return_value=[_doc(19, 0.016, "lexical")]), \
                 patch("rag.evaluate.build_plain_chain", return_value=plain_chain) as m_plain, \
                 patch("rag.evaluate.build_rag_chain", return_value=rag_chain) as m_rag:
                rc, _, _ = self._run_eval(["--no-cache"])

            self.assertEqual(rc, 0)
            m_plain.assert_called_once_with(use_cache=False)
            m_rag.assert_called_once_with(use_cache=False)
            cmp_md = (out_dir / "compare.md").read_text(encoding="utf-8")
            self.assertIn("plain ans", cmp_md)
            self.assertIn("rag ans [clueweb09-en0000-04-00019]", cmp_md)


if __name__ == "__main__":
    unittest.main()
