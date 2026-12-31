-- A15：来源成员，供 query 按 scope 筛选。结构变化时可重建。
CREATE TABLE scope_members (
    scope TEXT NOT NULL,
    forge TEXT NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    number INTEGER NOT NULL,
    PRIMARY KEY (scope, forge, owner, name, kind, number)
);
