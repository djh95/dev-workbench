"""本机使用指标的空实现与导出计算。"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from dev_workbench.domain.ports import SyncStatus
from dev_workbench.domain.shared.enums import ScopeName
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import ItemRef, require_utc

_EXPORT_VERSION = 1


class EmptyUsageLog:
    """不落盘的空实现。记录被丢弃，导出空指标。"""

    def record_visit(self, at: datetime) -> None:
        require_utc(at, "usage.visit.at")

    def record_sync(self, status: SyncStatus) -> None:
        del status

    def record_lag(self, scope: ScopeName, lag: timedelta) -> None:
        del scope
        _require_wait(lag, "usage.lag")

    def record_shown(self, ref: ItemRef, surface: str, at: datetime) -> None:
        del ref
        require_surface(surface)
        require_utc(at, "usage.shown.at")

    def record_irrelevant(
        self,
        ref: ItemRef,
        surface: str,
        signal_codes: Sequence[str],
        at: datetime,
    ) -> None:
        del ref, signal_codes
        require_surface(surface)
        require_utc(at, "usage.irrelevant.at")

    def record_acted(self, ref: ItemRef, surface: str, wait: timedelta, at: datetime) -> None:
        del ref
        require_surface(surface)
        _require_wait(wait, "usage.acted.wait")
        require_utc(at, "usage.acted.at")

    def export(self) -> str:
        return format_export((), (), {}, {}, ())


def require_surface(surface: str) -> str:
    if not surface or surface.strip() != surface:
        raise InvalidInputError(f"invalid usage surface: {surface!r}")
    return surface


def format_export(
    visit_days: Sequence[str],
    lags: Sequence[tuple[str, float]],
    shown: Mapping[str, frozenset[str]],
    irrelevant: Mapping[str, frozenset[str]],
    waits: Sequence[float],
) -> str:
    noise: dict[str, dict[str, float | int | None]] = {}
    surfaces = sorted(set(shown) | set(irrelevant))
    for surface in surfaces:
        shown_items = shown.get(surface, frozenset())
        shown_count = len(shown_items)
        irrelevant_count = len(irrelevant.get(surface, frozenset()) & shown_items)
        noise[surface] = {
            "irrelevant": irrelevant_count,
            "shown": shown_count,
            "ratio": None if shown_count == 0 else irrelevant_count / shown_count,
        }
    payload = {
        "version": _EXPORT_VERSION,
        "visit_days": len(tuple(visit_days)),
        "lags": [{"scope": scope, "seconds": seconds} for scope, seconds in lags],
        "noise": noise,
        "acted_wait_seconds": list(waits),
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def item_key(ref: ItemRef) -> str:
    return f"{ref.repo.forge}/{ref.repo.owner}/{ref.repo.name}/{ref.kind.value}/{ref.number}"


def _require_wait(value: timedelta, label: str) -> None:
    if value < timedelta(0):
        raise InvalidInputError(f"{label} must be >= 0")
