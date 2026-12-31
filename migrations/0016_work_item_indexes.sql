-- A17：文件与关联索引，以及来源暂存成员。结构变化时可重建。
CREATE TABLE item_files (
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    path TEXT NOT NULL,
    head_sha TEXT,
    PRIMARY KEY (forge, owner, name, kind, number, path),
    FOREIGN KEY (forge, owner, name, kind, number)
        REFERENCES items (forge, owner, name, kind, number)
        ON DELETE CASCADE
);

CREATE TABLE item_links (
    kind TEXT NOT NULL,
    source_forge TEXT NOT NULL,
    source_owner TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    source_number INTEGER NOT NULL,
    target_forge TEXT NOT NULL,
    target_owner TEXT NOT NULL,
    target_name TEXT NOT NULL,
    target_kind TEXT NOT NULL,
    target_number INTEGER NOT NULL,
    PRIMARY KEY (
        kind,
        source_forge, source_owner, source_name, source_kind, source_number,
        target_forge, target_owner, target_name, target_kind, target_number
    )
);

CREATE TABLE scope_staged (
    scope TEXT NOT NULL,
    run_id TEXT NOT NULL,
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    PRIMARY KEY (scope, run_id, forge, owner, name, kind, number)
);
