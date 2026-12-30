from datetime import UTC, datetime, timedelta, timezone

import pytest

from dev_workbench.domain.shared import (
    UNKNOWN,
    Account,
    Activity,
    ActivityKind,
    Checks,
    CheckState,
    CommitSha,
    InvalidInputError,
    IssueType,
    ItemKind,
    ItemRef,
    ItemState,
    Mention,
    Mergeable,
    Reason,
    RepoRef,
    ScopeName,
    Summary,
    Unknown,
)

REPO = RepoRef(forge="github", owner="octo", name="demo")
WHEN = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
PLUS8 = timezone(timedelta(hours=8))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("abcdef0", "abcdef0"),
        ("ABCDEF0", "abcdef0"),
        ("a" * 40, "a" * 40),
    ],
)
def test_commit_sha_normalizes_to_lowercase(raw: str, expected: str) -> None:
    assert CommitSha(raw).value == expected


@pytest.mark.parametrize("raw", ["abc", "xyz1234", "g" * 7, ""])
def test_commit_sha_rejects_invalid(raw: str) -> None:
    with pytest.raises(InvalidInputError, match="invalid commit sha"):
        CommitSha(raw)


@pytest.mark.parametrize(
    ("forge", "owner", "name"),
    [
        ("", "octo", "demo"),
        ("github", "-octo", "demo"),
        ("github", "octo", ""),
        ("github", ".", "demo"),
        ("github", "octo", ".."),
    ],
)
def test_repo_ref_rejects_empty_or_leading_hyphen(forge: str, owner: str, name: str) -> None:
    with pytest.raises(InvalidInputError, match="invalid repo"):
        RepoRef(forge=forge, owner=owner, name=name)


@pytest.mark.parametrize("number", [True, False, 0, -1, 1.5])
def test_item_ref_rejects_non_positive_int_including_bool(number: object) -> None:
    with pytest.raises(InvalidInputError, match="invalid item number"):
        ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=number)  # type: ignore[arg-type]


def test_item_ref_includes_kind_and_is_unique() -> None:
    pr = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
    issue = ItemRef(repo=REPO, kind=ItemKind.ISSUE, number=1)
    same = ItemRef(repo=REPO, kind=ItemKind.PULL_REQUEST, number=1)
    assert pr != issue
    assert pr == same
    assert {pr, issue, same} == {pr, issue}


@pytest.mark.parametrize(
    ("forge", "account_id", "login"),
    [
        ("", "1", "octo"),
        ("github", "-1", "octo"),
        ("github", "1", " octo"),
        ("github", "1", "oc to"),
        ("github", "1", "oc/to"),
        ("github", "1", ""),
    ],
)
def test_account_rejects_empty_hyphen_whitespace_or_slash(
    forge: str, account_id: str, login: str
) -> None:
    with pytest.raises(InvalidInputError, match="invalid account"):
        Account(forge=forge, id=account_id, login=login)


def test_account_equality_ignores_login() -> None:
    first = Account(forge="github", id="1", login="old")
    second = Account(forge="github", id="1", login="new")
    assert first == second


@pytest.mark.parametrize(
    "factory",
    [
        lambda: Mention(at=datetime(2026, 12, 30, 12, 0)),  # noqa: DTZ001  # 覆盖拒绝 naive 时间
        lambda: Activity(
            id="1",
            kind=ActivityKind.COMMENT,
            actor=None,
            at=datetime(2026, 12, 30, 12, 0),  # noqa: DTZ001  # 覆盖拒绝 naive 时间
        ),
        lambda: Summary(
            title="t",
            body="",
            url="https://example.test/1",
            author=None,
            state=ItemState.OPEN,
            created_at=datetime(2026, 12, 30, 12, 0),  # noqa: DTZ001  # 覆盖拒绝 naive 时间
            updated_at=WHEN,
        ),
    ],
)
def test_naive_datetime_is_rejected(factory: object) -> None:
    with pytest.raises(InvalidInputError, match="timezone-aware"):
        factory()  # type: ignore[operator]


def test_aware_datetime_normalizes_to_utc() -> None:
    local = datetime(2026, 12, 30, 20, 0, tzinfo=PLUS8)
    mention = Mention(at=local)
    assert mention.at == WHEN
    assert mention.at.tzinfo == UTC


def test_summary_private_unknown_is_expressible() -> None:
    summary = Summary(
        title="t",
        body="",
        url="https://example.test/1",
        author=None,
        state=ItemState.OPEN,
        created_at=WHEN,
        updated_at=WHEN,
    )
    assert summary.is_private is UNKNOWN
    assert isinstance(summary.is_private, Unknown)


def test_checks_mergeable_unknown_is_expressible() -> None:
    checks = Checks(state=CheckState.PENDING, mergeable=UNKNOWN)
    assert checks.mergeable is UNKNOWN


@pytest.mark.parametrize(
    ("current", "previous_state", "previous_at", "expected_changed"),
    [
        (CheckState.PASSED, None, None, WHEN),
        (CheckState.FAILED, CheckState.PASSED, WHEN, WHEN + timedelta(minutes=5)),
        (CheckState.PASSED, CheckState.FAILED, WHEN, WHEN + timedelta(minutes=5)),
        (CheckState.FAILED, CheckState.FAILED, WHEN, WHEN),
        (CheckState.PENDING, CheckState.FAILED, WHEN, WHEN),
        (CheckState.NONE, CheckState.PASSED, WHEN, WHEN),
    ],
)
def test_checks_with_previous_tracks_terminal_flip(
    current: CheckState,
    previous_state: CheckState | None,
    previous_at: datetime | None,
    expected_changed: datetime,
) -> None:
    previous = None
    if previous_state is not None:
        previous = Checks(
            state=previous_state,
            mergeable=Mergeable.CLEAN,
            last_terminal_state=previous_state,
            terminal_changed_at=previous_at,
        )
    now = WHEN if previous is None else WHEN + timedelta(minutes=5)
    result = Checks(state=current, mergeable=UNKNOWN).with_previous(previous, now)
    if current in {CheckState.PASSED, CheckState.FAILED}:
        assert result.last_terminal_state == current
    elif previous_state is None:
        assert result.last_terminal_state is None
    else:
        assert result.last_terminal_state == previous_state
    assert result.terminal_changed_at == expected_changed


def test_reason_params_are_frozen() -> None:
    params = {"n": 1}
    reason = Reason(code="conflict", params=params)
    params["n"] = 2
    assert reason.params["n"] == 1


def test_required_enums_exist() -> None:
    assert IssueType.BUG.value == "bug"
    assert ScopeName.DETAIL_REFRESH.value == "detail_refresh"
