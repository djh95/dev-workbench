"""对指定 PR 做一次按块 fetch，打印耗时和点数。日常测试不运行本脚本。"""

from __future__ import annotations

import argparse
import time

from dev_workbench.domain.shared.enums import ItemKind, Part
from dev_workbench.domain.shared.values import ItemRef, RepoRef
from dev_workbench.infra.forges.github.gateway import GitHubGateway


def main() -> None:
    parser = argparse.ArgumentParser(description="测量重型 PR 按块 fetch 的耗时和点数")
    parser.add_argument("owner")
    parser.add_argument("name")
    parser.add_argument("number", type=int)
    args = parser.parse_args()
    ref = ItemRef(RepoRef("github", args.owner, args.name), ItemKind.PULL_REQUEST, args.number)
    parts = frozenset({Part.SUMMARY, Part.FILES, Part.CHECKS, Part.REVIEWS, Part.ACTIVITIES})
    started = time.perf_counter()
    result = GitHubGateway().fetch((ref,), parts)
    elapsed = time.perf_counter() - started
    patch = result.patches[0] if result.patches else None
    files = None if patch is None or patch.files is None else len(patch.files.data.files)
    complete = None if patch is None or patch.files is None else patch.files.data.complete
    print(
        f"elapsed_seconds={elapsed:.3f} cost={result.cost} "
        f"files={files} files_complete={complete} "
        f"gone={len(result.gone)} inaccessible={len(result.inaccessible)}"
    )


if __name__ == "__main__":
    main()
