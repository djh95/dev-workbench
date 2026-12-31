-- B2：个人跟踪状态与服务端撤销令牌。个人数据，forget 不得删除。
CREATE TABLE user_tracking (
    owner_id TEXT NOT NULL,
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    seen_at TEXT,
    snooze_until TEXT,
    snooze_since TEXT,
    inbox_dismissed_at TEXT,
    inbox_dismissed_while_draft INTEGER NOT NULL,
    review_dismissed_at TEXT,
    followed INTEGER NOT NULL,
    review_pinned INTEGER NOT NULL,
    review_mark TEXT,
    marked_sha TEXT,
    marked_at TEXT,
    false_positives TEXT NOT NULL,
    PRIMARY KEY (owner_id, forge, owner, name, kind, number)
);

CREATE TABLE undo_tokens (
    token TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL,
    snapshot TEXT NOT NULL
);
