from datetime import UTC, datetime, timedelta

import pytest

from dev_workbench.domain import PullRequest, RepoPolicy, Viewer
from dev_workbench.domain.shared import (
    UNKNOWN,
    Account,
    Activities,
    Activity,
    ActivityKind,
    Checks,
    CheckState,
    CommitSha,
    FailedCheck,
    ItemKind,
    ItemRef,
    ItemState,
    Mergeable,
    RepoRef,
    Review,
    ReviewKind,
    Reviews,
    Summary,
    Thread,
    ThreadComment,
    Turn,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
HEAD = CommitSha("abcdef1")
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
BOT = Account(forge="github", id="3", login="ci-bot", is_bot=True)
VIEWER = Viewer(owner_id="local", me=ME)
NOW = WHEN + timedelta(hours=3)


def _summary(**kwargs: object) -> Summary:
    values: dict[str, object] = {
        "title": "t",
        "body": "b",
        "url": "https://example.com/1",
        "author": ME,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
        "head_sha": HEAD,
        "head_committed_at": WHEN,
    }
    values.update(kwargs)
    return Summary(**values)  # type: ignore[arg-type]


def _ready(**kwargs: object) -> PullRequest:
    values: dict[str, object] = {
        "ref": ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1),
        "summary": _summary(),
        "activities": Activities(items=()),
        "checks": Checks(state=CheckState.PASSED, mergeable=Mergeable.CLEAN),
        "reviews": Reviews(
            reviews=(
                Review(
                    id="ok",
                    author=OTHER,
                    kind=ReviewKind.APPROVED,
                    commit_sha=HEAD,
                    submitted_at=WHEN,
                ),
            )
        ),
    }
    values.update(kwargs)
    return PullRequest(**values)  # type: ignore[arg-type]


def _codes(pr: PullRequest, policy: RepoPolicy | None = None) -> tuple[str, ...]:
    blockers = pr.blockers(VIEWER, policy or RepoPolicy(), NOW)
    return tuple(blocker.reason.code for blocker in blockers)


def test_draft_is_first_blocker() -> None:
    pr = _ready(summary=_summary(is_draft=True))
    blockers = pr.blockers(VIEWER, RepoPolicy(), NOW)
    assert blockers[0].reason.code == "draft"
    assert blockers[0].turn == Turn.ME


@pytest.mark.parametrize("missing", ["checks", "reviews", "activities"])
def test_missing_part_is_syncing_and_skips_definite_codes(missing: str) -> None:
    pr = _ready(**{missing: None})
    codes = _codes(pr)
    assert "syncing" in codes
    assert "mergeable" not in codes
    assert "waiting_review" not in codes
    assert "conflict" not in codes
    assert "ci_failed" not in codes
    assert "awaiting_reply" not in codes
    syncing = next(
        blocker
        for blocker in pr.blockers(VIEWER, RepoPolicy(), NOW)
        if blocker.reason.code == "syncing"
    )
    assert syncing.turn == Turn.NOBODY


@pytest.mark.parametrize("missing", ["checks", "reviews", "activities"])
def test_draft_with_missing_part_keeps_draft_and_syncing(missing: str) -> None:
    pr = _ready(summary=_summary(is_draft=True), **{missing: None})
    codes = _codes(pr)
    assert codes[0] == "draft"
    assert "syncing" in codes


def test_conflict_when_platform_reports_conflict() -> None:
    pr = _ready(checks=Checks(state=CheckState.PASSED, mergeable=Mergeable.CONFLICT))
    assert "conflict" in _codes(pr)


def test_awaiting_reply_after_others_comment() -> None:
    later = WHEN + timedelta(hours=1)
    pr = _ready(
        activities=Activities(
            items=(
                Activity(
                    id="c1",
                    kind=ActivityKind.COMMENT,
                    actor=OTHER,
                    at=later,
                    body="please fix",
                    url="https://example.com/c",
                ),
            )
        )
    )
    blockers = pr.blockers(VIEWER, RepoPolicy(), NOW)
    reply = next(blocker for blocker in blockers if blocker.reason.code == "awaiting_reply")
    assert reply.since == later
    assert reply.reason.evidence_url == "https://example.com/c"


def test_bot_comment_is_not_awaiting_reply() -> None:
    later = WHEN + timedelta(hours=1)
    pr = _ready(
        activities=Activities(
            items=(
                Activity(
                    id="bot",
                    kind=ActivityKind.COMMENT,
                    actor=BOT,
                    at=later,
                    body="ci",
                ),
            )
        )
    )
    assert "awaiting_reply" not in _codes(pr)


def test_unresolved_thread_from_others_awaits_reply() -> None:
    later = WHEN + timedelta(minutes=20)
    pr = _ready(
        reviews=Reviews(
            reviews=(
                Review(
                    id="ok",
                    author=OTHER,
                    kind=ReviewKind.APPROVED,
                    commit_sha=HEAD,
                    submitted_at=WHEN,
                ),
            ),
            threads=(
                Thread(
                    id="t1",
                    path="a.py",
                    resolved=False,
                    comments=(ThreadComment(author=OTHER, at=later, body="nits"),),
                    url="https://example.com/t",
                ),
            ),
        )
    )
    assert "awaiting_reply" in _codes(pr)


def test_ci_failed_uses_failed_check_evidence() -> None:
    failed_at = WHEN + timedelta(minutes=5)
    pr = _ready(
        checks=Checks(
            state=CheckState.FAILED,
            mergeable=Mergeable.BLOCKED,
            failed=(FailedCheck(name="lint", url="https://example.com/lint"),),
            last_terminal_state=CheckState.FAILED,
            terminal_changed_at=failed_at,
        )
    )
    blockers = pr.blockers(VIEWER, RepoPolicy(), NOW)
    failed = next(blocker for blocker in blockers if blocker.reason.code == "ci_failed")
    assert failed.since == failed_at
    assert failed.reason.params["check"] == "lint"


def test_needs_update_when_policy_requires_up_to_date() -> None:
    pr = _ready(checks=Checks(state=CheckState.PASSED, mergeable=Mergeable.BEHIND))
    policy = RepoPolicy(require_up_to_date=True)
    assert "needs_update" in _codes(pr, policy)
    assert "needs_update" not in _codes(pr)


def test_needs_ci_trigger_until_human_comment() -> None:
    policy = RepoPolicy(ci_trigger_command="/ci run")
    waiting = _ready()
    assert "needs_ci_trigger" in _codes(waiting, policy)
    triggered = _ready(
        activities=Activities(
            items=(
                Activity(
                    id="go",
                    kind=ActivityKind.COMMENT,
                    actor=ME,
                    at=WHEN + timedelta(minutes=1),
                    body="/ci run",
                ),
            )
        )
    )
    assert "needs_ci_trigger" not in _codes(triggered, policy)


def test_waiting_checks_when_pending_or_mergeable_unknown() -> None:
    pending = _ready(checks=Checks(state=CheckState.PENDING, mergeable=Mergeable.BLOCKED))
    unknown = _ready(checks=Checks(state=CheckState.PASSED, mergeable=UNKNOWN))
    assert "waiting_checks" in _codes(pending)
    assert "waiting_checks" in _codes(unknown)
    unknown_blockers = unknown.blockers(VIEWER, RepoPolicy(), NOW)
    waiting = next(b for b in unknown_blockers if b.reason.code == "waiting_checks")
    assert waiting.turn == Turn.NOBODY
    assert "conflict" not in _codes(unknown)
    assert "mergeable" not in _codes(unknown)


def test_waiting_maintainer_when_label_matches() -> None:
    pr = _ready(summary=_summary(labels=("needs-maintainer",)))
    policy = RepoPolicy(maintainer_labels=frozenset({"needs-maintainer"}))
    blockers = pr.blockers(VIEWER, policy, NOW)
    maint = next(b for b in blockers if b.reason.code == "waiting_maintainer")
    assert maint.turn == Turn.MAINTAINER


def test_waiting_review_without_head_approval() -> None:
    pr = _ready(reviews=Reviews(reviews=()))
    blockers = pr.blockers(VIEWER, RepoPolicy(), NOW)
    waiting = next(b for b in blockers if b.reason.code == "waiting_review")
    assert waiting.turn == Turn.REVIEWER


@pytest.mark.parametrize(
    ("head_sha", "commit_sha"),
    [
        (HEAD, None),
        (None, HEAD),
        (HEAD, CommitSha("fffffff")),
    ],
)
def test_waiting_review_unless_approval_matches_head(
    head_sha: CommitSha | None, commit_sha: CommitSha | None
) -> None:
    pr = _ready(
        summary=_summary(head_sha=head_sha),
        reviews=Reviews(
            reviews=(
                Review(
                    id="ok",
                    author=OTHER,
                    kind=ReviewKind.APPROVED,
                    commit_sha=commit_sha,
                    submitted_at=WHEN,
                ),
            )
        ),
    )
    assert "waiting_review" in _codes(pr)


def test_mergeable_when_platform_clean() -> None:
    pr = _ready()
    blockers = pr.blockers(VIEWER, RepoPolicy(), NOW)
    assert blockers[0].reason.code == "mergeable"
    assert blockers[0].turn == Turn.MAINTAINER


def test_pending_checks_are_not_mergeable() -> None:
    pr = _ready(checks=Checks(state=CheckState.PENDING, mergeable=Mergeable.CLEAN))
    codes = _codes(pr)
    assert "waiting_checks" in codes
    assert "mergeable" not in codes


def test_manual_check_when_nothing_else_matches() -> None:
    pr = _ready(checks=Checks(state=CheckState.PASSED, mergeable=Mergeable.BLOCKED))
    assert _codes(pr) == ("manual_check",)
