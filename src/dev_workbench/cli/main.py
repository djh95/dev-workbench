from __future__ import annotations

import argparse
from pathlib import Path

from dev_workbench.app import (
    default_cli_paths,
    open_existing,
    query_my_prs_json,
    query_review_queue_json,
    render_push_handoff,
    render_review_handoff,
    run,
)
from dev_workbench.services.handoff import HandoffKind
from dev_workbench.services.my_prs import MyPrActionFilter, MyPrScope


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dev-workbench")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="前台启动本地工作台")
    sub.add_parser("open", help="打开已运行的工作台页面")
    listing = sub.add_parser("my-prs", help="只读查询我的 PR")
    listing.add_argument("--json", action="store_true", help="输出 JSON")
    listing.add_argument(
        "--scope", default=MyPrScope.ALL.value, choices=[s.value for s in MyPrScope]
    )
    listing.add_argument(
        "--action",
        default=None,
        choices=[item.value for item in MyPrActionFilter],
    )
    listing.add_argument("--output", type=Path, default=None, help="把结果写到文件")
    queue = sub.add_parser("review-queue", help="只读查询待我检视")
    queue.add_argument("--json", action="store_true", help="输出 JSON")
    queue.add_argument("--scope", default="mine", choices=["mine", "all"])
    queue.add_argument("--drafts", action="store_true", help="包含草稿")
    queue.add_argument("--output", type=Path, default=None, help="把结果写到文件")
    handoff = sub.add_parser("handoff", help="生成交接文本")
    handoff.add_argument("--repo", required=True, help="owner/name")
    handoff.add_argument("--number", required=True, type=int)
    handoff.add_argument(
        "--kind",
        default=HandoffKind.PUSH_MY_PR.value,
        choices=[item.value for item in HandoffKind],
    )
    args = parser.parse_args(argv)
    if args.command == "run":
        return run()
    if args.command == "open":
        return open_existing()
    data_directory, config_path = default_cli_paths()
    try:
        if args.command == "my-prs":
            text = query_my_prs_json(
                data_dir=data_directory,
                config_path=config_path,
                scope=args.scope,
                action=args.action,
            )
            return _print_or_write(text, args.output)
        if args.command == "review-queue":
            text = query_review_queue_json(
                data_dir=data_directory,
                config_path=config_path,
                only_mine=args.scope != "all",
                include_drafts=args.drafts,
            )
            return _print_or_write(text, args.output)
        render = (
            render_review_handoff
            if args.kind == HandoffKind.REVIEW_PR.value
            else render_push_handoff
        )
        text = render(
            data_dir=data_directory,
            config_path=config_path,
            repo=args.repo,
            number=args.number,
        )
        print(text, end="")
        return 0
    except (FileNotFoundError, ValueError) as err:
        print(err)
        return 1


def _print_or_write(text: str, output: Path | None) -> int:
    if output is None:
        print(text, end="")
        return 0
    output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
