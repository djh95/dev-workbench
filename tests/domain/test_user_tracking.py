from datetime import UTC, datetime, timedelta

from dev_workbench.domain.issue import Issue
from dev_workbench.domain.memory_tracking import MemoryTrackingRepository
from dev_workbench.domain.pull_request import PullRequest
from dev_workbench.domain.repo_policy import RepoPolicy
from dev_workbench.domain.shared.enums import ActivityKind, ItemKind, ItemState, ReviewMark
from dev_workbench.domain.shared.parts import Activities, Activity, Summary
from dev_workbench.domain.shared.values import Account, CommitSha, ItemRef, RepoRef
from dev_workbench.domain.user_tracking import UserTracking
from dev_workbench.domain.viewer import Viewer

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 31, 8, 0, tzinfo=UTC)
LATER = WHEN + timedelta(hours=1)
ME = Account(forge="github", id="1", login="me")
OTHER = Account(forge="github", id="2", login="other")
VIEWER = Viewer(owner_id="1", me=ME)
POLICY = RepoPolicy()
HEAD = CommitSha("abcdef1")
REF = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)


def _summary(**overrides: object) -> Summary:
    values: dict[str, object] = {
        "title": "t",
        "body": "body",
        "url": "https://example.com/1",
        "author": OTHER,
        "state": ItemState.OPEN,
        "created_at": WHEN,
        "updated_at": WHEN,
        "head_sha": HEAD,
        "head_committed_at": WHEN,
    }
    values.update(overrides)
    return Summary(**values)  # type: ignore[arg-type]


def _pr(**overrides: object) -> PullRequest:
    summary = overrides.pop("summary", _summary())
    activities = overrides.pop("activities", Activities(items=()))
    return PullRequest(ref=REF, summary=summary, activities=activities)  # type: ignore[arg-type]


def _tracking(**overrides: object) -> UserTracking:
    values: dict[str, object] = {"owner_id": "1", "ref": REF}
    values.update(overrides)
    return UserTracking(**values)  # type: ignore[arg-type]


def test_mark_seen_hides_until_new_activity() -> None:
    item = _pr()
    seen = _tracking().mark_seen(WHEN)
    assert seen.seen_at == WHEN
    assert seen.is_visible(item, VIEWER, POLICY, LATER) is False
    commented = _pr(
        activities=Activities(
            items=(Activity(id="c1", kind=ActivityKind.COMMENT, actor=OTHER, at=LATER),)
        )
    )
    assert seen.is_visible(commented, VIEWER, POLICY, LATER) is True


def test_snooze_until_time_or_new_activity() -> None:
    item = _pr()
    until = WHEN + timedelta(hours=2)
    snoozed = _tracking().snooze_until(until, WHEN)
    assert snoozed.is_visible(item, VIEWER, POLICY, LATER) is False
    assert snoozed.is_visible(item, VIEWER, POLICY, until) is True
    waiting = _tracking().snooze_until(None, WHEN)
    assert waiting.is_visible(item, VIEWER, POLICY, LATER) is False
    commented = _pr(
        activities=Activities(
            items=(Activity(id="c1", kind=ActivityKind.COMMENT, actor=OTHER, at=LATER),)
        )
    )
    assert waiting.is_visible(commented, VIEWER, POLICY, LATER) is True


def test_inbox_and_review_dismiss_are_independent() -> None:
    item = _pr()
    inbox = _tracking().dismiss_inbox(WHEN)
    review = _tracking().dismiss_review(WHEN)
    assert inbox.is_visible(item, VIEWER, POLICY, LATER) is False
    assert review.is_visible(item, VIEWER, POLICY, LATER) is True
    assert inbox.restore_inbox().is_visible(item, VIEWER, POLICY, LATER) is True
    assert review.restore_review().review_dismissed_at is None


def test_inbox_dismiss_returns_when_mentioned_again() -> None:
    dismissed = _tracking().dismiss_inbox(WHEN)
    mentioned = _pr(
        activities=Activities(
            items=(
                Activity(
                    id="m1",
                    kind=ActivityKind.COMMENT,
                    actor=OTHER,
                    at=LATER,
                    body="please look @me",
                ),
            )
        )
    )
    assert dismissed.is_visible(mentioned, VIEWER, POLICY, LATER) is True


def test_draft_dismiss_restores_when_ready() -> None:
    draft = _pr(summary=_summary(is_draft=True))
    hidden = _tracking().dismiss_inbox(WHEN, while_draft=True)
    assert hidden.is_visible(draft, VIEWER, POLICY, LATER) is False
    ready = _pr(summary=_summary(is_draft=False))
    assert hidden.is_visible(ready, VIEWER, POLICY, LATER) is True


def test_follow_and_pin_are_independent() -> None:
    followed = _tracking().set_followed(True)
    pinned = _tracking().set_review_pinned(True)
    assert followed.followed is True
    assert followed.review_pinned is False
    assert pinned.review_pinned is True
    assert pinned.followed is False


def test_review_mark_binds_head_and_time() -> None:
    marked = _tracking().set_review_mark(ReviewMark.PARTIAL, HEAD, WHEN)
    assert marked.review_mark is ReviewMark.PARTIAL
    assert marked.marked_sha == HEAD
    assert marked.marked_at == WHEN
    done = marked.set_review_mark(ReviewMark.DONE, HEAD, LATER)
    assert done.review_mark is ReviewMark.DONE
    assert done.marked_at == LATER


def test_irrelevant_signals_are_recorded() -> None:
    hidden = _tracking().dismiss_inbox(WHEN, ("mention", "path"))
    assert hidden.false_positives == ("mention", "path")


def test_memory_repository_returns_default_and_saves() -> None:
    repo = MemoryTrackingRepository()
    assert repo.get("1", REF) == UserTracking(owner_id="1", ref=REF)
    saved = _tracking().set_followed(True)
    repo.save(saved)
    assert repo.get("1", REF).followed is True
    assert repo.all("1")[REF].followed is True
    assert repo.all("2") == {}


def test_missing_activities_do_not_count_as_new_activity() -> None:
    unseen_parts = PullRequest(ref=REF, summary=_summary())
    assert unseen_parts.activities is None
    seen = _tracking().mark_seen(WHEN)
    assert seen.is_visible(unseen_parts, VIEWER, POLICY, LATER) is False
    snoozed = _tracking().snooze_until(WHEN + timedelta(hours=2), WHEN)
    assert snoozed.is_visible(unseen_parts, VIEWER, POLICY, LATER) is False
    pushed = PullRequest(
        ref=REF,
        summary=_summary(head_committed_at=LATER),
    )
    assert seen.is_visible(pushed, VIEWER, POLICY, LATER) is True
    mentioned = PullRequest(
        ref=REF,
        summary=_summary(body="please look @me", created_at=LATER, updated_at=LATER),
    )
    assert mentioned.activities is None
    assert seen.is_visible(mentioned, VIEWER, POLICY, LATER) is True


def test_issue_visibility_uses_same_inbox_rules() -> None:
    issue = Issue(
        ref=ItemRef(repo=REPO, kind=ItemKind.ISSUE, number=2),
        summary=_summary(),
        activities=Activities(items=()),
    )
    tracking = UserTracking(owner_id="1", ref=issue.ref).dismiss_inbox(WHEN)
    assert tracking.is_visible(issue, VIEWER, POLICY, LATER) is False
