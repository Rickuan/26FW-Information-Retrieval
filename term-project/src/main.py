"""term-project 唯一入口：`uv run python src/main.py <子命令> [選項]`（在 term-project/ 下執行）。

本檔只維護「子命令 → 模組」註冊表（CONTRACTS §1.3）。每個子命令模組實作三項：
- `HELP: str`：一行說明
- `add_arguments(parser: argparse.ArgumentParser) -> None`：加入自己的選項
- `run(args: argparse.Namespace) -> int`：執行並回傳 exit code

只匯入被選中的子命令模組；模組尚不存在時，呼叫該子命令會回報「尚未實作」。
成員 B 的子命令由 B 以 PR 新增或修改註冊列（CONTRACTS §1）。說明與錯誤訊息寫到 stderr。
"""

from __future__ import annotations

import argparse
import importlib
import sys

# 子命令 → (模組, 負責人)
COMMANDS: dict[str, tuple[str, str]] = {
    "env": ("qe_ir.core.env", "A"),
    "data": ("qe_ir.data.wands", "A"),
    "index": ("qe_ir.engine.index", "A"),
    "run": ("qe_ir.experiments.runs", "A"),
    "verify": ("qe_ir.experiments.verify", "A"),
    "rank-report": ("qe_ir.experiments.rank_experiments", "A"),
    "demo": ("qe_ir.demo.web", "A"),
    "reproduce": ("qe_ir.experiments.reproduce", "A"),
    "qe": ("qe_ir.expansion.qe", "B"),
    "eval": ("qe_ir.evaluation.evaluate", "B"),
    "analysis": ("qe_ir.evaluation.analysis", "B"),
    "figures": ("qe_ir.evaluation.plots", "B"),
}

NOT_IMPLEMENTED = 2


class _Parser(argparse.ArgumentParser):
    """說明寫到 stderr；參數錯誤時附上 epilog。"""

    def print_help(self, file=None) -> None:
        super().print_help(file or sys.stderr)

    def error(self, message: str):
        self.print_usage(sys.stderr)
        extra = f"\n{self.epilog}" if self.epilog else ""
        self.exit(2, f"{self.prog}: error: {message}{extra}\n")


def _usage() -> str:
    width = max(len(n) for n in COMMANDS)
    rows = "\n".join(
        f"  {name:<{width}}  {module}（成員 {owner}）" for name, (module, owner) in COMMANDS.items()
    )
    return (
        "用法：uv run python src/main.py <子命令> [選項]\n"
        f"子命令：\n{rows}\n"
        "各子命令的選項：uv run python src/main.py <子命令> -h"
    )


def not_implemented(name: str) -> int:
    """子命令尚未實作時的統一訊息；骨架模組的 run() 也呼叫它。"""
    print(f"子命令 {name!r} 尚未實作", file=sys.stderr)
    return NOT_IMPLEMENTED


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(_usage(), file=sys.stderr)
        return 0 if argv else 2
    name = argv[0]
    if name not in COMMANDS:
        print(f"未知的子命令 {name!r}\n{_usage()}", file=sys.stderr)
        return 2
    module_name = COMMANDS[name][0]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:
            raise
        return not_implemented(name)
    if not hasattr(module, "run"):
        return not_implemented(name)
    parser = _Parser(prog=f"main.py {name}", description=getattr(module, "HELP", None))
    module.add_arguments(parser)
    return int(module.run(parser.parse_args(argv[1:])))


if __name__ == "__main__":
    sys.exit(main())
