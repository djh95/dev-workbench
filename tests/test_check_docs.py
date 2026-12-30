"""文档检查脚本覆盖行数、链接、任务数字和依赖环。"""

from __future__ import annotations

from pathlib import Path

from check_docs import check_cycles, check_line_counts, check_links, collect_errors, repo_root


def test_current_docs_pass() -> None:
    assert collect_errors(repo_root()) == []


def test_line_count_over_limit(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (tmp_path / "AGENTS.md").write_text("ok\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("ok\n", encoding="utf-8")
    (docs / "too-long.md").write_text("x\n" * 151, encoding="utf-8")
    errors = check_line_counts(tmp_path)
    assert errors == ["docs/too-long.md 有 151 行，超过 150 行"]


def test_missing_relative_link(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("见 [缺页](docs/missing.md)\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("ok\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    errors = check_links(tmp_path)
    assert errors == ["AGENTS.md 链接不存在：docs/missing.md"]


def test_dependency_cycle() -> None:
    errors = check_cycles({"A1": ("A2",), "A2": ("A1",)})
    assert errors
    assert "依赖成环" in errors[0]
