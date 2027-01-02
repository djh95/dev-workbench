# 领域模型

领域层用对象表达业务。数据和行为放在一起：调用方问对象要结论，不自己拆字段判断。
个人核心阶段的具体接口签名见 [interfaces](interfaces.md)。

## 对象关系

```text
RepoRef + RepoPolicy（经 RepositoryCatalog 提供）
WorkItem（按 ItemRef 唯一）
  ├── PullRequest ── Files, Checks, Reviews
  └── Issue
WorkItem 1 ── * Activity / Link

Account（平台账号，按稳定 ID 判等）
Viewer（本机使用者的跨仓库视角；M4 起由 User 按角色/能力组装）
(owner_id, ItemRef) ── UserTracking
(owner_id, ItemRef) ── AgentSession（当前会话与历史）
Module ── RepositoryScope, owners（M5）
Notification ── WorkItem, recipient ── * Delivery（M6）
```

## 实体与核心对象

| 对象 | 状态 | 行为示例 |
|---|---|---|
| `WorkItem`（抽象） | `ItemRef`、摘要、活动、链接 | 活动挂在实体上；`involves(viewer)` 返回 bool，已获取证据能判定涉及则为真，机器人 @我计入涉及；相关块尚未获取且已获取部分不能判定时返回假，调用方须视为未知。`last_mention` 只计人类 @，平台或名单机器人 @我时为 `None`；与 `last_human_activity` 一样，块未获取时返回 `None` 不是确认没有 |
| `PullRequest` | 文件、检查、评审 | 各块为 `None` 表示尚未获取；`involves` 还看评审请求、评审作者、线程评论作者，以及评审/线程正文里的 @（含机器人）；`blockers(viewer, policy, now)` 按规格表给出阻塞原因；`reviews_by` 留给后续任务 |
| `Issue` | 类型、标签 | `classify(policy)` 按仓库 `issue_types`、标签和标题前缀归为缺陷、RFC/设计、功能、跟踪；判断不了为其他。类型只用于筛选 |
| `Viewer` | 归属键、主账号、别名账号、关注路径、关键词 | `owns(account)`、`matched_paths(repo, files)`；路径按目录前缀或 glob 命中 |
| `RepoPolicy` | 仓库规则、机器人名单 | `is_bot(account)`：先看平台标记，再用名单补充 |
| `Blocker` | 原因、轮到谁、依据时间 | 具体规则由 `BlockerRule` 实现，由 `PullRequest.blockers` 汇总 |
| `User`（M4 引入） | 本机身份、角色与偏好 | `can(capability, repo)` |
| `UserTracking` | 已读、延后、收件箱/检视各自忽略、关注、手动入队、检视标记 | `mark_seen()`、`snooze_until()`、`dismiss_inbox()`、`dismiss_review()`、`is_visible(item, viewer, policy, now)` |
| `AgentSession` | 条目、入口、会话 ID、名字、工作目录、是否当前 | `bind(entry, session_id)`、`archive()`、`restore_as_current()` |
| `Module`（M5） | 路径与标签范围、负责人 | `covers(item)`、`suggest_owner(item)` |
| `Notification`（M6） | 类型、条目、接收人、发起人 | `dedup_key()`、`can_send(history, now)` |
| `Delivery`（M6） | 渠道、状态、外部 ID | `mark_sent()`、`mark_unknown()` |

## 值对象

不可变，按值比较，创建时校验：`ItemRef`（含平台、仓库、类型、编号）、`RepoRef`、`CommitSha`、`Account`、`Reason`、`Mention`、`UndoToken`、`Relation`。`CommitSha` 存为小写十六进制。`ItemRef.number` 必须是正整数，不接受布尔值。`RepoRef` 与 `Account` 的标识段不能为空，也不能以 `-` 开头；登录名还不能含空白或 `/`。跨模块时间必须带时区，并归一为 UTC。`Summary.is_private` 未知时按私有处理。
需要区分「尚未获取」和「平台无法判断」的字段（如可合并状态），后者用显式的 `UNKNOWN` 表示；其余字段的 `None` 含义见 [interfaces](interfaces.md#通用约定)。
`Checks` 负责在领域层维护 `PASSED ↔ FAILED` 终态翻转（`with_previous`），不把状态判断下沉到仓储。
分块数据（`Summary`、`Files`、`Checks`、`Reviews`、`Activities`、`Links`、`ItemPatch`）是跨模块传递的不可变记录；`Activity` 作为分块记录随 `Activities` 落地。`WorkItem` 与 `PullRequest` 持有这些块；某块为 `None` 表示尚未获取。

## 领域策略

会增减的判断各自成为对象，实现同一接口：

| 接口 | 实现示例 | 使用方 |
|---|---|---|
| `BlockerRule` | 冲突、待回复、CI 失败、等评审 | `PullRequest.blockers` |
| `RelevanceSignal` | 参与、@、引用、路径、同文件、关键词、手动关注 | `InboxService` |
| `QueueRule` | 可评审、可合入、长期无人处理 | `TriageBoard`（M5） |
| `RepoPolicy` | 各仓库的 CI 触发、合入要求、机器人名单、大改动阈值 | `PullRequest`、`UserTracking`、`ReviewProgress` |

`ReviewProgress` 由 `PullRequest`、`Viewer`、`UserTracking`、`RepoPolicy`、上次进度和来源集合计算得出，是值对象。评审块未获取时保持上次状态，并标为同步中。
`ItemDelta` 由 `WorkItem` 与 `UserTracking.seen_at` 计算得出，表达「距离上次点开看」的新提交、新评论、新评审和检查变化，是值对象，供详情页展示与摘要生成复用。

## 接口（由基础设施层实现）

- `WorkItemRepository`、`TrackingRepository`、`AgentSessionRepository`、`SyncStateRepository`、`UsageLog`、`Clock`
- `LocalAgent`：检测本机入口，并按会话 ID 创建或恢复。
- `ModelClient`：只读、无工具、固定结构化输出的模型调用接口（M3 首个实现为 GitHub Models 免费额度）。
- `UserRepository`（M4）、`DeliveryRepository`（M6）
- `ForgeGateway`：读取平台数据并返回分块补丁 `ItemPatch`，由仓储合成实体。写能力是单独的 `ForgeWriter`（M6）。
- F4 定义上述仓储、平台与时钟接口及配套类型；内存假实现分别由 F10、F11 落地。F10 的内存仓储、同步状态和固定时钟假实现放在领域层；读取系统时钟的实现放在基础设施层。A3 在基础设施层落地条目缓存的 SQLite 写入与读取；A15 补齐查询与清理；A17 补齐索引与范围成员；同步状态由 A16 补齐。F11 的 `ForgeGateway` 内存假实现放在基础设施层。A1 的 GitHub 客户端也放在基础设施层。A11 的按块 `fetch` 映射、A2 的我创建的 PR 列表映射、C2 的 Issue、涉及我的搜索与交叉引用都放在同一 GitHub 适配目录。A12 落地 `AgentSession` 与 `AgentSessionRepository`：内存假实现放在领域层，SQLite 实现放在基础设施层；同一条目同时只有一个当前会话，`forget` 不删会话绑定和前缀 prompt。A13 落地 `LocalAgent`：内存假实现放在领域层，Cursor 编辑器与 CLI 实现放在基础设施层；未安装的入口不出现。A18 在应用层落地条目会话服务：按已绑定入口、仓库覆盖、默认入口选用；按 ID 恢复失败时降级；私有或可见性未知且未允许时不把内容交给外部模型。A14 在应用层补齐创建新会话、用其他工具创建或继续、查看历史和切换确认；切换或新开时交出上一会话本机地址。A9 落地 `UsageLog`：空实现放在领域层，SQLite 实现放在基础设施层；使用指标是本机记录，不上传。B1 落地 `UserTracking`、`ReviewProgress` 与 `TrackingRepository`：内存假实现放在领域层；缺块时 `ReviewProgress.of` 保持上次状态并标为同步中。B5 补全状态表：从上到下匹配，机器人评论不计入新回复，手动标记绑定当时头提交。B12 在应用层落地 `TrackingService`、`ReviewRow` 与 `ReviewService` 的协议与内存假实现。B2 在基础设施层落地 `TrackingRepository` 的 SQLite 实现，并在应用层补上带 15 分钟撤销令牌的 `TrackingService`；`forget` 不删个人跟踪数据。B7 落地检视队列筛选、大改动标记与本地标记。B13 落地只读待我检视页。B14 落地待我检视页本地标记。B10 落地「检视这个 PR」交接模板与只读命令行。C3 落地 `RelevanceSignal` 与 `RelevanceContext`：七种信号各自给出理由，跨仓库策略经 `RepositoryCatalog` 读取。评估我的开放 PR 的同文件信号时，调用方必须填按条目的 `my_open_pr_files`。C4 落地关联列表计算：明确关系、编号引用和共享文件，同一目标去重。C5 在应用层落地 `InboxSource` 与 `InboxService`：同一条目只出现一次，放在最靠前的分组。C7 先落地 `DetailService`：返回摘要、最近活动、状态依据与关联列表。
- `SyncScope`、`ScopeBatch`、`SyncService` 由 A5 在应用层落地。各来源实现 `SyncScope`；`SyncService` 负责一轮同步、断点与状态。A10 落地 `DetailRefreshScope`：按过期条件、15 分钟 TTL、消失成员复核和优先级补取详情。M1 先补文件、检查、评审和活动；C2 落地后详情刷新同时补 `LINKS`。
- `NotificationChannel`：投递通知（M6）。
- 配置与备份对象见 [storage-sync](specs/storage-sync.md)；自定义视图见 [views](specs/views.md)；账号关联见 [account-links](specs/account-links.md)。
- 本机 TOML 由 `LocalConfig` 加载；SQLite 连接与迁移在基础设施层，不进入领域判断。F7 由配置构建 `RepositoryCatalog`。

接口按用例需要定义，不做通用的万能仓储。仓储和平台接口同时服务于测试替身与并行开发。

## 面向对象的边界

- 个人核心阶段的实体采用不可变数据类，状态变更方法返回新实例并守住不变量，外部不能直接改字段。
- 继承只用于真正的「是一个」，最多两层。其余用组合。
- 随时间变化的状态（如 PR 检视阶段）用值对象或枚举表示，不做成子类。
- 共享实体上没有「我」的概念，凡是和个人有关的行为都接收 `Viewer`。
- 时间由调用方传入，领域对象不读系统时钟。
- 不为每个类配一个接口。只有存在替换需要或隔离 I/O 时才定义接口。
- 数据库行、平台响应、领域实体、视图模型是不同对象，转换集中在映射器里。
- A19 把条目会话服务接到我的 PR 页，主按钮打开当前会话。A20 再接 `…` 菜单。B11 把同一套绑定与菜单接到待我检视页。其他工具只列出当前入口以外的已安装入口。恢复失败时可复制「检视这个 PR」交接文本。页面只调用应用服务，改状态用 POST。
