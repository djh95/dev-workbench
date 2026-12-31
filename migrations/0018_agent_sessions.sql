-- A12：条目会话绑定与仓库前缀 prompt。个人数据，缓存清理不得删除。
CREATE TABLE agent_sessions (
    owner_id TEXT NOT NULL,
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    entry TEXT NOT NULL,
    session_id TEXT NOT NULL,
    session_name TEXT NOT NULL,
    work_dir TEXT NOT NULL,
    is_current INTEGER NOT NULL,
    last_opened_at TEXT NOT NULL,
    PRIMARY KEY (owner_id, forge, owner, name, kind, number, entry, session_id)
);

CREATE UNIQUE INDEX agent_sessions_one_current
ON agent_sessions (owner_id, forge, owner, name, kind, number)
WHERE is_current = 1;

CREATE TABLE repo_prefix_prompts (
    owner_id TEXT NOT NULL,
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    prompt TEXT NOT NULL,
    PRIMARY KEY (owner_id, forge, owner, name)
);
