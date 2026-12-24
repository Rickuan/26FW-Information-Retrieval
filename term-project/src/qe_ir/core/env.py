"""`env` 子命令：環境檢查（T00-01）。

輸出每一項的 PASS／WARN／FAIL：Python 版本（依 pyproject 的 requires-python）、RAM、
可用磁碟空間；加上 `--verify` 時另外檢查 verify 分組需要的 Java 與 pyserini，缺少時 WARN。
RAM 與磁碟的 WARN 門檻取自 config `[env]`。只用標準函式庫，不新增依賴。任一項 FAIL 時 exit code 為 1。
"""

from __future__ import annotations

import argparse
import ctypes
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

HELP = "環境檢查：Python、RAM、磁碟；--verify 另檢查 Java 與 pyserini"

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # src/qe_ir/core/env.py → term-project/


@dataclass
class Check:
    name: str
    status: str  # PASS / WARN / FAIL
    detail: str


def required_python(pyproject: Path = PROJECT_ROOT / "pyproject.toml") -> tuple[int, int]:
    """從 pyproject 的 `requires-python = ">=X.Y"` 取得最低版本。"""
    with pyproject.open("rb") as fh:
        spec = tomllib.load(fh)["project"]["requires-python"]
    m = re.search(r">=\s*(\d+)\.(\d+)", spec)
    if not m:
        raise ValueError(f"無法解析 requires-python：{spec!r}")
    return int(m.group(1)), int(m.group(2))


def check_python(version: tuple[int, int], minimum: tuple[int, int]) -> Check:
    ver = f"{version[0]}.{version[1]}"
    need = f"{minimum[0]}.{minimum[1]}"
    if version >= minimum:
        return Check("python", "PASS", f"{ver}（需要 ≥ {need}）")
    return Check("python", "FAIL", f"{ver}（需要 ≥ {need}）")


def total_ram_gb() -> float | None:
    """實體記憶體總量（GB）；Linux／macOS 用 sysconf，Windows 用 GlobalMemoryStatusEx。"""
    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024**3
        if sys.platform == "win32":
            class _MemStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            stat = _MemStatus()
            stat.dwLength = ctypes.sizeof(_MemStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))  # type: ignore[attr-defined]
            return stat.ullTotalPhys / 1024**3
    except (OSError, ValueError, AttributeError):
        pass
    return None


def check_threshold(name: str, value_gb: float | None, warn_below: float) -> Check:
    if value_gb is None:
        return Check(name, "WARN", "無法取得")
    status = "PASS" if value_gb >= warn_below else "WARN"
    return Check(name, status, f"{value_gb:.1f} GB（建議 ≥ {warn_below:g} GB）")


def check_java() -> Check:
    java = shutil.which("java")
    if java is None:
        return Check("java", "WARN", "找不到 java（Pyserini 驗證需要 JDK 21）")
    try:
        out = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=20)
        first = (out.stderr or out.stdout).strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError) as exc:
        return Check("java", "WARN", f"{java} 無法執行：{exc}")
    return Check("java", "PASS", first)


def check_module(module: str, group: str) -> Check:
    if importlib.util.find_spec(module) is None:
        return Check(module, "WARN", f"未安裝（uv sync --group {group}）")
    return Check(module, "PASS", "已安裝")


def collect(verify: bool, ram_warn_gb: float, disk_warn_gb: float) -> list[Check]:
    """執行全部檢查；門檻（GB）由呼叫端自 config `[env]` 傳入。"""
    disk = shutil.disk_usage(PROJECT_ROOT).free / 1024**3
    checks = [
        check_python(sys.version_info[:2], required_python()),
        check_threshold("ram", total_ram_gb(), ram_warn_gb),
        check_threshold("disk_free", disk, disk_warn_gb),
    ]
    if verify:
        checks += [check_java(), check_module("pyserini", "verify")]
    return checks


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--verify", action="store_true",
                        help="另外檢查 verify 分組（Java、pyserini），缺少時 WARN")


def run(args: argparse.Namespace) -> int:
    from qe_ir.core.config import get_config

    cfg = get_config()
    checks = collect(args.verify, cfg.get("env", "ram_warn_gb"), cfg.get("env", "disk_warn_gb"))
    width = max(len(c.name) for c in checks)
    for c in checks:
        print(f"[{c.status}] {c.name:<{width}}  {c.detail}")
    return 1 if any(c.status == "FAIL" for c in checks) else 0
