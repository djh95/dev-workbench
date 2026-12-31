-- A9：本机使用指标。本机记录，需要迁移，不上传。
CREATE TABLE usage_visits (
    day TEXT PRIMARY KEY
);

CREATE TABLE usage_syncs (
    id INTEGER PRIMARY KEY,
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
    recorded_at TEXT NOT NULL
);

CREATE TABLE usage_lags (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,
    lag_us INTEGER NOT NULL
);

CREATE TABLE usage_shown (
    surface TEXT NOT NULL,
    item_key TEXT NOT NULL,
    shown_at TEXT NOT NULL,
    PRIMARY KEY (surface, item_key)
);

CREATE TABLE usage_irrelevant (
    surface TEXT NOT NULL,
    item_key TEXT NOT NULL,
    signal_codes TEXT NOT NULL,
    marked_at TEXT NOT NULL,
    PRIMARY KEY (surface, item_key)
);

CREATE TABLE usage_acted (
    id INTEGER PRIMARY KEY,
    item_key TEXT NOT NULL,
    surface TEXT NOT NULL,
    wait_us INTEGER NOT NULL,
    acted_at TEXT NOT NULL
);
