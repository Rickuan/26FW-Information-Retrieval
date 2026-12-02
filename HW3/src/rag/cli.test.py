"""`rag/cli.py` 單元測試（不依賴 fixtures 或 Ollama）。"""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main
from langchain_core.documents import Document
from rag.config import BuildNotDoneError


def _fake_doc(n: int = 1, words: int = 35) -> Document:
    text = " ".join(f"w{i}" for i in range(words))
    return Document(
        page_content=text,
        metadata={
            "docid": n,
            "trec_id": f"clueweb09-en0000-04-{n:05d}",
            "url": f"http://example.com/{n}",
            "pid": n,
            "score": 0.032787,
            "rank": 1,
            "sources": ["lexical", "semantic"],
        },
    )


class CliTest(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main.main(["query", *argv])
        return rc, out.getvalue(), err.getvalue()

    def test_compare_and_mode_mutually_exclusive(self) -> None:
        rc, _, err = self._run_cli(["hello", "--compare", "--mode", "lexical"])
        self.assertEqual(rc, 2)
        self.assertIn("--compare", err)

    def test_invalid_k_and_empty_query(self) -> None:
        rc_k, _, err_k = self._run_cli(["hello", "--k", "0"])
        self.assertEqual(rc_k, 2)
        self.assertIn("--k", err_k)

        rc_q, _, err_q = self._run_cli(["   "])
        self.assertEqual(rc_q, 2)
        self.assertIn("query", err_q)

    def test_compare_early_fail_on_build_not_done(self) -> None:
        with patch("rag.cli.require_build_done", side_effect=BuildNotDoneError("not built")), \
             patch("rag.cli._run_plain", side_effect=AssertionError("should not run plain")):
            rc, out, err = self._run_cli(["hello", "--compare"])
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertIn("前置檢查失敗", err)

    def test_unexpected_error_hides_traceback(self) -> None:
        with patch("rag.cli.retrieve", side_effect=KeyError("docid 999")):
            rc, _, err = self._run_cli(["hello", "--mode", "hybrid"])
        self.assertEqual(rc, 1)
        self.assertNotIn("Traceback", err)
        self.assertIn("查詢失敗", err)

    def test_plain_mode_and_no_cache(self) -> None:
        fake_chain = MagicMock()
        fake_chain.invoke.return_value = "plain answer"
        with patch("rag.cli.build_plain_chain", return_value=fake_chain) as mock_plain:
            rc, out, err = self._run_cli(["hello", "--mode", "none", "--no-cache"])
        self.assertEqual(rc, 0)
        mock_plain.assert_called_once_with(use_cache=False)
        self.assertIn("=== Answer (mode: none) ===", out)
        self.assertIn("plain answer", out)
        self.assertIn("mode=none", err)

    def test_rag_mode_show_context_and_preview_truncation(self) -> None:
        fake_chain = MagicMock()
        fake_chain.invoke.return_value = "rag answer [clueweb09-en0000-04-00001]"
        with patch("rag.cli.retrieve", return_value=[_fake_doc(1, words=35)]), \
             patch("rag.cli.build_rag_chain", return_value=fake_chain):
            rc, out, err = self._run_cli(["hello", "--mode", "hybrid", "--show-context"])
        self.assertEqual(rc, 0)
        self.assertIn("=== Answer (mode: hybrid) ===", out)
        self.assertIn("=== References ===", out)
        self.assertIn("1. Document ID#: clueweb09-en0000-04-00001", out)
        self.assertIn("w29...", out)
        self.assertNotIn("w30", out.split("=== References ===")[1])
        self.assertIn("=== Context (mode: hybrid) ===", err)

    def test_compare_runs_both_modes(self) -> None:
        plain_chain = MagicMock()
        plain_chain.invoke.return_value = "no rag"
        rag_chain = MagicMock()
        rag_chain.invoke.return_value = "with rag"
        with patch("rag.cli.require_build_done", return_value={"status": "done"}), \
             patch("rag.cli.retrieve", return_value=[_fake_doc(2, words=10)]), \
             patch("rag.cli.build_plain_chain", return_value=plain_chain), \
             patch("rag.cli.build_rag_chain", return_value=rag_chain):
            rc, out, _ = self._run_cli(["hello", "--compare"])
        self.assertEqual(rc, 0)
        self.assertIn("=== Answer (mode: none) ===", out)
        self.assertIn("=== Answer (mode: hybrid) ===", out)


if __name__ == "__main__":
    unittest.main()
