import json
from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain.shared.enums import ItemKind, ScopeName
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import ItemRef, RepoRef
from dev_workbench.domain.usage_log import EmptyUsageLog, format_export

WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
REPO = RepoRef("github", "octo", "demo")
ITEM = ItemRef(REPO, ItemKind.PULL_REQUEST, 1)


def test_empty_usage_log_exports_blank_metrics() -> None:
    log = EmptyUsageLog()
    log.record_visit(WHEN)
    log.record_lag(ScopeName.AUTHORED, timedelta(seconds=3))
    log.record_shown(ITEM, "inbox:watch", WHEN)
    payload = json.loads(log.export())
    assert payload == {
        "version": 1,
        "visit_days": 0,
        "lags": [],
        "noise": {},
        "acted_wait_seconds": [],
    }


@pytest.mark.parametrize(
    ("shown", "irrelevant", "ratio"),
    [
        (
            {"inbox:watch": frozenset({"a", "b", "c", "d", "e"})},
            {"inbox:watch": frozenset({"a"})},
            0.2,
        ),
        ({"inbox:watch": frozenset()}, {"inbox:watch": frozenset({"a"})}, None),
        (
            {"inbox:watch": frozenset({"a", "b"})},
            {"inbox:watch": frozenset({"a", "c"})},
            0.5,
        ),
        ({}, {}, None),
    ],
)
def test_noise_uses_shown_count_as_denominator(
    shown: dict[str, frozenset[str]],
    irrelevant: dict[str, frozenset[str]],
    ratio: float | None,
) -> None:
    payload = json.loads(format_export((), (), shown, irrelevant, ()))
    if not shown and not irrelevant:
        assert payload["noise"] == {}
        return
    noise = payload["noise"]["inbox:watch"]
    assert noise["ratio"] == ratio
    if "c" in irrelevant.get("inbox:watch", frozenset()):
        assert noise["irrelevant"] == 1
        assert noise["shown"] == 2


def test_empty_usage_log_rejects_naive_time_and_negative_wait() -> None:
    log = EmptyUsageLog()
    with pytest.raises(InvalidInputError):
        log.record_visit(datetime(2026, 12, 31, 8, 0))  # noqa: DTZ001  # 覆盖拒绝 naive 时间
    with pytest.raises(InvalidInputError):
        log.record_acted(ITEM, "my_prs", timedelta(seconds=-1), WHEN)
