"""`src/main.py` 單元測試：--help 列出 CONTRACTS §1.3 全部子命令；未實作的子命令回報「尚未實作」。"""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import main

# CONTRACTS §1.3 的子命令表
EXPECTED = ["env", "data", "index", "run", "verify", "rank-report", "demo", "reproduce",
            "qe", "eval", "analysis", "figures"]


def _call(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = main.main(argv)
    return rc, out.getvalue(), err.getvalue()


class MainTest(unittest.TestCase):
    def test_registry_matches_contract(self) -> None:
        self.assertEqual(list(main.COMMANDS), EXPECTED)

    def test_help_lists_all_subcommands(self) -> None:
        rc, _, err = _call(["--help"])
        self.assertEqual(rc, 0)
        for name in EXPECTED:
            self.assertIn(name, err)

    def test_no_args_prints_usage(self) -> None:
        rc, _, err = _call([])
        self.assertEqual(rc, 2)
        self.assertIn("用法", err)

    def test_unknown_subcommand(self) -> None:
        rc, _, err = _call(["nope"])
        self.assertEqual(rc, 2)
        self.assertIn("未知的子命令", err)

    def test_unimplemented_subcommands(self) -> None:
        # 骨架模組（沒有 run()）與 B 尚未建立的模組都回報「尚未實作」
        for name in ["rank-report", "demo", "reproduce",  # index（T02-02）、run（T02-03）、verify（T02-06）、eval（T06-04）已實作
                     "qe", "analysis", "figures"]:
            with self.subTest(name=name):
                rc, _, err = _call([name])
                self.assertEqual(rc, main.NOT_IMPLEMENTED)
                self.assertIn("尚未實作", err)

    def test_implemented_subcommand_help(self) -> None:
        # argparse 的 -h 以 SystemExit(0) 結束
        for name in ("env", "index", "run", "verify", "eval"):
            with self.subTest(name=name), self.assertRaises(SystemExit) as ctx:
                _call([name, "-h"])
            self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
