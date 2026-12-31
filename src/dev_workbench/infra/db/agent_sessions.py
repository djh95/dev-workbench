"""AgentSessionRepository 的 SQLite 实现。"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import datetime

from dev_workbench.domain.agent_session import AgentSession, require_session_text
from dev_workbench.domain.shared.enums import ItemKind
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.values import ItemRef, RepoRef
from dev_workbench.infra.db.connection import Database


class SqliteAgentSessionRepository:
    """按 owner_id 保存会话绑定和仓库前缀 prompt。"""

    def __init__(self, database: Database) -> None:
        self._database = database

    def current(self, owner_id: str, ref: ItemRef) -> AgentSession | None:
        row = (
            self._database.connect()
            .execute(
                """
                SELECT * FROM agent_sessions
                WHERE owner_id = ? AND forge = ? AND owner = ? AND name = ?
                  AND kind = ? AND number = ? AND is_current = 1
                """,
                (owner_id, *_item_key(ref)),
            )
            .fetchone()
        )
        return None if row is None else _row_session(row)

    def history(self, owner_id: str, ref: ItemRef) -> Sequence[AgentSession]:
        rows = self._database.connect().execute(
            """
            SELECT * FROM agent_sessions
            WHERE owner_id = ? AND forge = ? AND owner = ? AND name = ?
              AND kind = ? AND number = ?
            ORDER BY last_opened_at DESC
            """,
            (owner_id, *_item_key(ref)),
        )
        return tuple(_row_session(row) for row in rows)

    def save(self, session: AgentSession) -> None:
        key = (session.owner_id, *_item_key(session.ref))
        with self._database.immediate() as connection:
            if session.is_current:
                connection.execute(
                    """
                    UPDATE agent_sessions SET is_current = 0
                    WHERE owner_id = ? AND forge = ? AND owner = ? AND name = ?
                      AND kind = ? AND number = ?
                    """,
                    key,
                )
            connection.execute(
                """
                INSERT INTO agent_sessions (
                    owner_id, forge, owner, name, kind, number, entry, session_id,
                    session_name, work_dir, is_current, last_opened_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, forge, owner, name, kind, number, entry, session_id)
                DO UPDATE SET
                    session_name = excluded.session_name,
                    work_dir = excluded.work_dir,
                    is_current = excluded.is_current,
                    last_opened_at = excluded.last_opened_at
                """,
                (
                    session.owner_id,
                    *_item_key(session.ref),
                    session.entry,
                    session.session_id,
                    session.name,
                    session.work_dir,
                    1 if session.is_current else 0,
                    session.last_opened_at.isoformat(),
                ),
            )

    def prefix_prompt(self, owner_id: str, repo: RepoRef) -> str:
        row = (
            self._database.connect()
            .execute(
                """
                SELECT prompt FROM repo_prefix_prompts
                WHERE owner_id = ? AND forge = ? AND owner = ? AND name = ?
                """,
                (owner_id, repo.forge, repo.owner, repo.name),
            )
            .fetchone()
        )
        return "" if row is None else str(row["prompt"])

    def save_prefix_prompt(self, owner_id: str, repo: RepoRef, prompt: str) -> None:
        if not isinstance(prompt, str):
            raise InvalidInputError("prefix prompt must be a string")
        require_session_text(owner_id, "prompt.owner_id")
        with self._database.immediate() as connection:
            connection.execute(
                """
                INSERT INTO repo_prefix_prompts (owner_id, forge, owner, name, prompt)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, forge, owner, name) DO UPDATE SET prompt = excluded.prompt
                """,
                (owner_id, repo.forge, repo.owner, repo.name, prompt),
            )


def _item_key(ref: ItemRef) -> tuple[str, str, str, str, int]:
    return (ref.repo.forge, ref.repo.owner, ref.repo.name, ref.kind.value, ref.number)


def _row_session(row: sqlite3.Row) -> AgentSession:
    return AgentSession(
        owner_id=str(row["owner_id"]),
        ref=ItemRef(
            repo=RepoRef(forge=str(row["forge"]), owner=str(row["owner"]), name=str(row["name"])),
            kind=ItemKind(str(row["kind"])),
            number=int(row["number"]),
        ),
        entry=str(row["entry"]),
        session_id=str(row["session_id"]),
        name=str(row["session_name"]),
        work_dir=str(row["work_dir"]),
        is_current=bool(int(row["is_current"])),
        last_opened_at=datetime.fromisoformat(str(row["last_opened_at"])),
    )
