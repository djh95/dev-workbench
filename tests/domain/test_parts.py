from datetime import UTC, datetime, timedelta, timezone

import pytest

from dev_workbench.domain.shared import (
    UNKNOWN,
    Account,
    Activities,
    Activity,
    ActivityKind,
    Checks,
    CheckState,
    InvalidInputError,
    ItemState,
    Mergeable,
    Review,
    ReviewKind,
    Summary,
    ThreadComment,
    Unknown,
)

WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 30, 13, 0, tzinfo=UTC)
PLUS8 = timezone(timedelta(hours=8))
AUTHOR = Account(forge="github", id="1", login="octo")


def _summary(**overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": "t",
        "body": "b",
        "url": "https://example.com/1",
        "author": AUTHOR,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
    }
    values.update(overrides)
    return Summary(**values)  # type: ignore[arg-type]


def test_summary_defaults_private_to_unknown() -> None:
    assert _summary().is_private is UNKNOWN
    assert _summary().is_private is Unknown.UNKNOWN


def test_summary_normalizes_aware_datetimes() -> None:
    summary = _summary(created_at=datetime(2026, 12, 30, 20, 0, tzinfo=PLUS8))
    assert summary.created_at == WHEN
    assert summary.created_at.tzinfo == UTC


def test_summary_rejects_naive_datetime() -> None:
    with pytest.raises(InvalidInputError, match="timezone-aware"):
        _summary(created_at=datetime(2026, 12, 30, 12, 0))  # noqa: DTZ001  # 覆盖拒绝 naive 时间


@pytest.mark.parametrize(
    ("previous_state", "current_state", "expect_flip"),
    [
        (CheckState.PASSED, CheckState.FAILED, True),
        (CheckState.FAILED, CheckState.PASSED, True),
        (CheckState.PASSED, CheckState.PASSED, False),
        (CheckState.FAILED, CheckState.FAILED, False),
    ],
)
def test_checks_terminal_flip(
    previous_state: CheckState, current_state: CheckState, expect_flip: bool
) -> None:
    previous = Checks(
        state=previous_state,
        mergeable=Mergeable.CLEAN,
        last_terminal_state=previous_state,
        terminal_changed_at=WHEN,
    )
    current = Checks(state=current_state, mergeable=Mergeable.CLEAN)
    result = current.with_previous(previous, LATER)
    assert result.last_terminal_state == current_state
    if expect_flip:
        assert result.terminal_changed_at == LATER
    else:
        assert result.terminal_changed_at == WHEN


def test_checks_pending_keeps_previous_terminal() -> None:
    previous = Checks(
        state=CheckState.PASSED,
        mergeable=Mergeable.CLEAN,
        last_terminal_state=CheckState.PASSED,
        terminal_changed_at=WHEN,
    )
    pending = Checks(state=CheckState.PENDING, mergeable=UNKNOWN)
    kept = pending.with_previous(previous, LATER)
    assert kept.last_terminal_state == CheckState.PASSED
    assert kept.terminal_changed_at == WHEN
    flipped = Checks(state=CheckState.FAILED, mergeable=Mergeable.CLEAN).with_previous(kept, LATER)
    assert flipped.last_terminal_state == CheckState.FAILED
    assert flipped.terminal_changed_at == LATER


def test_checks_first_terminal_without_previous() -> None:
    result = Checks(state=CheckState.PASSED, mergeable=UNKNOWN).with_previous(None, WHEN)
    assert result.last_terminal_state == CheckState.PASSED
    assert result.terminal_changed_at == WHEN


def test_checks_rejects_non_terminal_last_state() -> None:
    with pytest.raises(InvalidInputError, match="last_terminal_state"):
        Checks(
            state=CheckState.PENDING,
            mergeable=UNKNOWN,
            last_terminal_state=CheckState.PENDING,
        )


def test_activity_and_review_require_utc() -> None:
    activity = Activity(
        id="a1",
        kind=ActivityKind.COMMENT,
        actor=AUTHOR,
        at=datetime(2026, 12, 30, 20, 0, tzinfo=PLUS8),
    )
    review = Review(
        id="r1",
        author=AUTHOR,
        kind=ReviewKind.COMMENTED,
        commit_sha=None,
        submitted_at=datetime(2026, 12, 30, 20, 0, tzinfo=PLUS8),
    )
    comment = ThreadComment(author=AUTHOR, at=datetime(2026, 12, 30, 20, 0, tzinfo=PLUS8))
    assert activity.at == WHEN
    assert review.submitted_at == WHEN
    assert comment.at == WHEN
    assert Activities(items=(activity,)).complete is True
