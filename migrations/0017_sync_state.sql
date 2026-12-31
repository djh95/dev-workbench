-- A16：同步水位和状态。结构变化时可重建。
CREATE TABLE sync_states (
    owner_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    watermark TEXT,
    resume_cursor TEXT,
    run_id TEXT,
    run_started_at TEXT,
    last_reconciled_at TEXT,
    PRIMARY KEY (owner_id, scope)
);

CREATE TABLE sync_statuses (
    owner_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    last_success_at TEXT,
    duration_us INTEGER,
    fetched INTEGER NOT NULL,
    progress_total INTEGER,
    cost INTEGER NOT NULL,
    search_requests INTEGER NOT NULL,
    error_code TEXT,
    retry_at TEXT,
    running INTEGER NOT NULL,
    PRIMARY KEY (owner_id, scope)
);
