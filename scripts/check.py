"""一条命令跑完格式、类型、测试、分层和文档检查。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_step(command: list[str]) -> None:
    completed = subprocess.run(command, cwd=ROOT, check=False)  # noqa: S603  # 命令由本脚本固定构造
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def main() -> int:
    python = sys.executable
    run_step([python, "-m", "ruff", "format", "--check", "."])
    run_step([python, "-m", "ruff", "check", "."])
    run_step([python, "-m", "mypy"])
    run_step([python, "-m", "pytest"])
    run_step([python, "-m", "importlinter.cli", "lint-imports"])
    run_step([python, "scripts/check_docs.py"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
