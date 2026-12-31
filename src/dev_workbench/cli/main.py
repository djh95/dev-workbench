from __future__ import annotations

import argparse

from dev_workbench.app import open_existing, run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dev-workbench")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="前台启动本地工作台")
    sub.add_parser("open", help="打开已运行的工作台页面")
    args = parser.parse_args(argv)
    if args.command == "run":
        return run()
    return open_existing()


if __name__ == "__main__":
    raise SystemExit(main())
