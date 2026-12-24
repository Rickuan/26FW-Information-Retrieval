"""`qe_ir/core/env.py` 單元測試：PASS／WARN／FAIL 判定與 verify 分組的檢查。"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from qe_ir.core import env
from qe_ir.core.config import CONFIG_PATH, load_config


class EnvTest(unittest.TestCase):
    def test_required_python_from_pyproject(self) -> None:
        self.assertEqual(env.required_python(), (3, 12))

    def test_check_python(self) -> None:
        self.assertEqual(env.check_python((3, 12), (3, 12)).status, "PASS")
        self.assertEqual(env.check_python((3, 13), (3, 12)).status, "PASS")
        self.assertEqual(env.check_python((3, 11), (3, 12)).status, "FAIL")

    def test_check_threshold(self) -> None:
        self.assertEqual(env.check_threshold("ram", 16.0, 8.0).status, "PASS")
        self.assertEqual(env.check_threshold("ram", 4.0, 8.0).status, "WARN")
        self.assertEqual(env.check_threshold("ram", None, 8.0).status, "WARN")

    def test_missing_java_is_warn(self) -> None:
        with patch("qe_ir.core.env.shutil.which", return_value=None):
            self.assertEqual(env.check_java().status, "WARN")

    def test_missing_module_is_warn(self) -> None:
        check = env.check_module("surely_not_a_real_module_xyz", "verify")
        self.assertEqual(check.status, "WARN")
        self.assertIn("--group verify", check.detail)

    def test_verify_checks_only_with_flag(self) -> None:
        names = [c.name for c in env.collect(False, 8.0, 5.0)]
        self.assertEqual(names, ["python", "ram", "disk_free"])
        with patch("qe_ir.core.env.check_java", return_value=env.Check("java", "WARN", "x")):
            names = [c.name for c in env.collect(True, 8.0, 5.0)]
        self.assertEqual(names, ["python", "ram", "disk_free", "java", "pyserini"])

    def test_thresholds_from_config(self) -> None:
        # 門檻取自 config [env]：設成極大值時 RAM 與磁碟都會 WARN
        with patch("qe_ir.core.env.total_ram_gb", return_value=16.0):
            checks = {c.name: c.status for c in env.collect(False, 1e9, 1e9)}
            self.assertEqual((checks["ram"], checks["disk_free"]), ("WARN", "WARN"))
            checks = {c.name: c.status for c in env.collect(False, 1.0, 0.0)}
            self.assertEqual((checks["ram"], checks["disk_free"]), ("PASS", "PASS"))
        captured = {}

        def fake_collect(verify, ram, disk):
            captured.update(ram=ram, disk=disk)
            return [env.Check("python", "PASS", "ok")]

        cfg = load_config(CONFIG_PATH, None)
        with patch("qe_ir.core.env.collect", side_effect=fake_collect), \
                patch("qe_ir.core.config.get_config", return_value=cfg), \
                contextlib.redirect_stdout(io.StringIO()):
            env.run(argparse.Namespace(verify=False))
        self.assertEqual(captured, {"ram": cfg.get("env", "ram_warn_gb"), "disk": cfg.get("env", "disk_warn_gb")})

    def test_run_exit_code(self) -> None:
        out = io.StringIO()
        fail = [env.Check("python", "FAIL", "3.11")]
        warn = [env.Check("ram", "WARN", "4 GB")]
        with contextlib.redirect_stdout(out):
            with patch("qe_ir.core.env.collect", return_value=fail):
                self.assertEqual(env.run(argparse.Namespace(verify=False)), 1)
            with patch("qe_ir.core.env.collect", return_value=warn):
                self.assertEqual(env.run(argparse.Namespace(verify=False)), 0)
        self.assertIn("[FAIL] python", out.getvalue())
        self.assertIn("[WARN] ram", out.getvalue())


if __name__ == "__main__":
    unittest.main()
