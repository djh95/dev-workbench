-- A3：条目缓存与分块。结构变化时可重建。
CREATE TABLE items (
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    summary_json TEXT NOT NULL,
    summary_fetched_at TEXT NOT NULL,
    summary_head_sha TEXT,
    PRIMARY KEY (forge, owner, name, kind, number)
);

CREATE TABLE item_parts (
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    part TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    head_sha TEXT,
    PRIMARY KEY (forge, owner, name, kind, number, part),
    FOREIGN KEY (forge, owner, name, kind, number)
        REFERENCES items (forge, owner, name, kind, number)
        ON DELETE CASCADE
);
