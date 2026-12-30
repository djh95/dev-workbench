# 领域模型

领域层用对象表达业务。数据和行为放在一起：调用方问对象要结论，不自己拆字段判断。

## 对象关系

```text
Repository 1 ── * WorkItem
                    ├── PullRequest ── Change, CheckSummary, Review*
                    └── Issue
                  WorkItem 1 ── * Activity / Link

Account（平台账号）
User（本机使用者）── Viewer（在某仓库的视角与角色）
(User, WorkItem) ── UserTracking
Module ── RepositoryScope, owners
Notification ── WorkItem, recipient ── * Delivery
```

## 实体

| 实体 | 状态 | 行为示例 |
|---|---|---|
| `Repository` | 平台、名称、仓库约定 | `contains(path)`、`policy` |
| `WorkItem`（抽象） | 标识、标题、作者、状态、活动、链接 | `involves(viewer)`、`mentions(viewer)`、`last_human_activity()`、`is_stale(now, days)` |
| `PullRequest` | 头提交、变更、检查、评审 | `blockers(viewer, now)`、`reviews_by(account)`、`touches(paths)` |
| `Issue` | 类型、标签 | `classify()`、`linked_fixes()` |
| `User` | 本机身份、偏好 | `viewer_for(repo)`、`can(capability, repo)` |
| `UserTracking` | 已读位置、延后、忽略、检视标记 | `mark_seen()`、`snooze()`、`dismiss()`、`is_visible(item, now)` |
| `Module` | 路径与标签范围、负责人 | `covers(item)`、`suggest_owner(item)` |
| `Notification` | 类型、条目、接收人、发起人 | `dedup_key()`、`can_send(history, now)` |
| `Delivery` | 渠道、状态、外部 ID | `mark_sent()`、`mark_unknown()` |

## 值对象

不可变，按值比较，创建时校验：`ItemRef`、`RepoRef`、`CommitSha`、`FilePath`、`PathSet`、`TimeWindow`、`Reason`。
`ItemRef` 由平台、仓库和编号组成，唯一确定一个条目。
平台给不出的信息用显式的 `UNKNOWN` 表示。

## 领域策略

会增减的判断各自成为对象，实现同一接口：

| 接口 | 实现示例 | 使用方 |
|---|---|---|
| `BlockerRule` | 冲突、待回复、CI 失败、等评审 | `PullRequest.blockers` |
| `RelevanceSignal` | 参与、@、引用、路径、关键词 | `RelevanceEvaluator` |
| `QueueRule` | 可评审、可合入、长期无人处理 | `TriageBoard` |
| `RepoPolicy` | 各仓库的 CI 触发与合入要求 | `PullRequest` |

`ReviewProgress` 由 `PullRequest`、`Viewer`、`UserTracking` 计算得出，是值对象。

## 接口（由基础设施层实现）

- `WorkItemRepository`、`UserRepository`、`TrackingRepository`、`DeliveryRepository`
- `ForgeGateway`：读取平台数据并返回领域对象。写能力是单独的 `ForgeWriter`。
- `NotificationChannel`：投递通知。
- 配置与备份对象见 [storage-sync](specs/storage-sync.md)。
- 自定义视图对象见 [views](specs/views.md)。
- 账号关联对象见 [account-links](specs/account-links.md)。
- `Clock`

接口按用例需要定义，不做通用的万能仓储。仓储和平台接口同时服务于测试替身与并行开发。

## 面向对象的边界

- 实体自己守住约束。例如 `Delivery` 只能按允许的顺序变更状态，外部不能直接改字段。
- 继承只用于真正的「是一个」，最多两层。其余用组合。
- 随时间变化的状态（如 PR 所处阶段）用值对象或状态对象表示，不做成子类。
- 共享实体上没有「我」的概念，凡是和个人有关的行为都接收 `Viewer`。
- 时间由调用方传入，领域对象不读系统时钟。
- 不为每个类配一个接口。只有存在替换需要或隔离 I/O 时才定义接口。
- 数据库行、平台响应、领域实体、视图模型是不同对象，转换集中在映射器里。
