"""校验任务表、路线图数字、依赖图、文档行数和相对链接。"""

from __future__ import annotations

import re
from pathlib import Path

DOC_LINE_LIMIT = 150
TASK_ID_RE = re.compile(r"^[A-Z][0-9]+$")
TABLE_ROW_RE = re.compile(r"^\|(.+)\|$")
LINK_RE = re.compile(r"(?<!!)\[[^\]]*]\(([^)]+)\)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$")
TOTAL_RE = re.compile(r"合计约\s*([0-9]+(?:\.[0-9]+)?)\s*人日")
OVERVIEW_ROW_RE = re.compile(
    r"^\|\s*\[[^\]]+]\((tasks/[^)]+)\)\s*\|\s*([0-9]+)\s*\|\s*([0-9]+(?:\.[0-9]+)?)\s*\|$"
)
ROADMAP_ROW_RE = re.compile(r"^\|\s*(M[0-9])\s+[^|]*\|\s*([0-9]+(?:\.[0-9]+)?)\s*\|")

GROUP_FILES = (
    "docs/tasks/core.md",
    "docs/tasks/personal.md",
    "docs/tasks/distribute.md",
    "docs/tasks/community.md",
    "docs/tasks/notify.md",
)
MILESTONE_GROUPS = {
    "core": ("M0", "M1"),
    "personal": ("M2", "M3"),
    "distribute": ("M4",),
    "community": ("M5", "M7"),
    "notify": ("M6",),
}


class DocCheckError(Exception):
    """文档检查未通过。"""


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def markdown_files(root: Path) -> list[Path]:
    files = [root / "AGENTS.md", root / "README.md"]
    files.extend(sorted((root / "docs").rglob("*.md")))
    return [path for path in files if path.is_file()]


def check_line_counts(root: Path) -> list[str]:
    errors: list[str] = []
    for path in markdown_files(root):
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        if line_count > DOC_LINE_LIMIT:
            rel = path.relative_to(root).as_posix()
            errors.append(f"{rel} 有 {line_count} 行，超过 {DOC_LINE_LIMIT} 行")
    return errors


def heading_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if match is None:
            continue
        title = match.group(1)
        slug = re.sub(r"[^\w\u4e00-\u9fff\- ]+", "", title, flags=re.UNICODE)
        slug = slug.strip().lower().replace(" ", "-")
        anchors.add(slug)
    return anchors


def check_links(root: Path) -> list[str]:
    errors: list[str] = []
    for path in markdown_files(root):
        text = path.read_text(encoding="utf-8")
        for raw_target in LINK_RE.findall(text):
            target = raw_target.strip()
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            file_part, _, anchor = target.partition("#")
            dest = path if file_part == "" else (path.parent / file_part).resolve()
            try:
                dest.relative_to(root.resolve())
            except ValueError:
                errors.append(f"{path.relative_to(root).as_posix()} 链接越出仓库：{target}")
                continue
            if not dest.exists():
                errors.append(f"{path.relative_to(root).as_posix()} 链接不存在：{target}")
                continue
            if anchor and dest.suffix == ".md":
                anchors = heading_anchors(dest.read_text(encoding="utf-8"))
                if anchor not in anchors:
                    errors.append(f"{path.relative_to(root).as_posix()} 锚点不存在：{target}")
    return errors


def split_row(line: str) -> list[str] | None:
    match = TABLE_ROW_RE.match(line.strip())
    if match is None:
        return None
    cells = [cell.strip() for cell in match.group(1).split("|")]
    if cells and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
        return None
    return cells


def parse_task_table(path: Path) -> list[tuple[str, float, tuple[str, ...]]]:
    rows: list[tuple[str, float, tuple[str, ...]]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = split_row(line)
        if cells is None or len(cells) < 4:
            continue
        task_id = cells[0]
        if TASK_ID_RE.fullmatch(task_id) is None:
            continue
        days = float(cells[3])
        dep_text = cells[2]
        if dep_text in {"—", "-", ""}:
            deps: tuple[str, ...] = ()
        else:
            deps = tuple(part.strip() for part in dep_text.split(",") if part.strip())
        rows.append((task_id, days, deps))
    return rows


def parse_group_total(path: Path) -> float:
    match = TOTAL_RE.search(path.read_text(encoding="utf-8"))
    if match is None:
        raise DocCheckError(f"{path.as_posix()} 缺少合计人日")
    return float(match.group(1))


def parse_overview(path: Path) -> list[tuple[str, int, float]]:
    rows: list[tuple[str, int, float]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = OVERVIEW_ROW_RE.match(line.strip())
        if match is None:
            continue
        rows.append((match.group(1), int(match.group(2)), float(match.group(3))))
    return rows


def parse_roadmap_days(path: Path) -> dict[str, float]:
    days: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = ROADMAP_ROW_RE.match(line.strip())
        if match is None:
            continue
        days[match.group(1)] = float(match.group(2))
    return days


def overview_lookup(
    overview_by_file: dict[str, tuple[int, float]], rel: str
) -> tuple[int, float] | None:
    found = overview_by_file.get(rel.removeprefix("docs/"))
    if found is not None:
        return found
    return overview_by_file.get(rel)


def check_group_against_overview(
    rel: str,
    tasks: list[tuple[str, float, tuple[str, ...]]],
    total: float,
    overview_by_file: dict[str, tuple[int, float]],
) -> list[str]:
    errors: list[str] = []
    summed = round(sum(days for _, days, _ in tasks), 1)
    if summed != total:
        errors.append(f"{rel} 任务人日合计 {summed}，与文中合计 {total} 不一致")
    expected = overview_lookup(overview_by_file, rel)
    if expected is None:
        errors.append(f"docs/tasks.md 未列出 {rel}")
        return errors
    count, days = expected
    if count != len(tasks):
        errors.append(f"{rel} 任务数 {len(tasks)}，总览写 {count}")
    if days != total:
        errors.append(f"{rel} 合计 {total}，总览写 {days}")
    return errors


def collect_group_tasks(
    root: Path,
) -> tuple[list[str], dict[str, str], dict[str, tuple[str, ...]], dict[str, float]]:
    errors: list[str] = []
    overview = parse_overview(root / "docs/tasks.md")
    overview_by_file = {rel: (count, days) for rel, count, days in overview}
    all_ids: dict[str, str] = {}
    all_deps: dict[str, tuple[str, ...]] = {}
    group_days: dict[str, float] = {}
    for rel in GROUP_FILES:
        path = root / rel
        tasks = parse_task_table(path)
        total = parse_group_total(path)
        errors.extend(check_group_against_overview(rel, tasks, total, overview_by_file))
        group_days[Path(rel).stem] = total
        for task_id, _days, deps in tasks:
            if task_id in all_ids:
                errors.append(f"任务编号重复：{task_id}")
            all_ids[task_id] = rel
            all_deps[task_id] = deps
    return errors, all_ids, all_deps, group_days


def check_missing_deps(all_ids: dict[str, str], all_deps: dict[str, tuple[str, ...]]) -> list[str]:
    errors: list[str] = []
    for task_id, deps in all_deps.items():
        for dep in deps:
            if dep not in all_ids:
                errors.append(f"{task_id} 依赖不存在的任务 {dep}")
    return errors


def check_roadmap_groups(root: Path, group_days: dict[str, float]) -> list[str]:
    errors: list[str] = []
    roadmap = parse_roadmap_days(root / "docs/roadmap.md")
    for group_name, milestones in MILESTONE_GROUPS.items():
        expected_days = round(sum(roadmap.get(item, 0.0) for item in milestones), 1)
        actual = group_days.get(group_name)
        if actual is None:
            errors.append(f"缺少分组 {group_name}")
            continue
        if actual != expected_days:
            errors.append(
                f"{group_name} 合计 {actual}，路线图 {', '.join(milestones)} 合计 {expected_days}"
            )
    return errors


def check_task_numbers(root: Path) -> list[str]:
    errors, all_ids, all_deps, group_days = collect_group_tasks(root)
    errors.extend(check_missing_deps(all_ids, all_deps))
    errors.extend(check_cycles(all_deps))
    errors.extend(check_roadmap_groups(root, group_days))
    return errors


def check_cycles(deps: dict[str, tuple[str, ...]]) -> list[str]:
    errors: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def walk(task_id: str, stack: list[str]) -> None:
        if task_id in visiting:
            cycle = " -> ".join([*stack, task_id])
            errors.append(f"依赖成环：{cycle}")
            return
        if task_id in visited:
            return
        visiting.add(task_id)
        for dep in deps.get(task_id, ()):
            if dep in deps:
                walk(dep, [*stack, task_id])
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in deps:
        walk(task_id, [])
    return errors


def collect_errors(root: Path | None = None) -> list[str]:
    base = repo_root() if root is None else root
    errors: list[str] = []
    errors.extend(check_line_counts(base))
    errors.extend(check_links(base))
    errors.extend(check_task_numbers(base))
    return errors


def main() -> int:
    errors = collect_errors()
    if errors:
        for item in errors:
            print(item)
        return 1
    print("docs ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
