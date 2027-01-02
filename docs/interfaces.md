# 模块接口（草案 v0）

个人核心阶段（M1–M3）的接口定义在 [`contracts/core_v0.py`](../contracts/core_v0.py)。
评审通过后，由下表任务按里程碑拆入正式代码并补齐假实现与契约测试。`F8`、`F9`、`F2`–`F4` 落地期间仍按段替换草案。`F4` 完成后，已落地的段改为只读；`A12`、`A13`、`A18`、`A14` 仍可把会话端口补进草案，其他后续任务改正式代码和本文。全部落地后删除草案文件。
M4 以后的接口在对应关口通过后再定义。

## 接口归属

| 接口 | 定义 | 实现 | 主要使用方 |
|---|---|---|---|
| 值对象（含 `CommitSha`、`ItemRef`、`Mention`、`Reason`）、枚举（含 `IssueType`、`ScopeName`）、错误 | F8 | F8 | 全部 |
| 分块数据（含 `Checks.with_previous`；`Activity` 作为分块记录） | F9 | F9 | 全部 |
| `WorkItem`、`PullRequest`，以及把活动挂到实体上 | F2 | F2 | 全部 |
| `WorkItem` 上依赖 `Viewer`、`RepoPolicy` 的方法 | F2 | F3 | 收件箱、诊断、社区看板 |
| `Issue` | C1 | C1 | M3 同步、规则与服务 |
| `Viewer`、`RepoPolicy`、`RepositoryCatalog`、`Blocker`、`BlockerRule` | F3 | F3、F7、A4 | 规则与服务 |
| `ForgeGateway` | F4 | F11 假实现；A1 实现客户端；A11 实现 `fetch`；A2 映射我创建的 PR；B3 补文件列表续页；C2 补 Issue、涉及我的搜索与交叉引用 | 同步 |
| `WorkItemRepository`、`SyncStateRepository`、`SyncState`、`SyncStatus`、`Clock` | F4 | F10 假实现；A3 写入读取；A15 查询与清理；A17 索引与范围成员；A16 同步状态 | 同步与服务 |
| `AgentSession`、`AgentSessionRepository` | A12 | A12 内存假实现与 SQLite | 条目会话 |
| `LocalAgent` | A13 | A13 内存假实现与 Cursor 入口；A14 补 `session_record_path` | 条目会话 |
| 条目会话服务 | A18 | A18 已落地；A14 补菜单用例；A19 接到我的 PR 页打开当前会话；A20 接 `…` 菜单；B11 接到待我检视页，恢复失败时复制检视交接文本 | 页面、命令行 |
| `Page`（含 `required_capability`） | F6 | 各页面 | `app.py` |
| `SessionService`、`ItemCard`、`MyPrQuery`、`MyPullRequestsService`（协议与假实现） | F7 | F7、A6 | 页面、命令行 |
| `SyncScope`、`ScopeBatch`、`SyncService` | A5 | A5、A10、B4、B8、C13 | 同步调度、页面、命令行 |
| `HandoffService` | A8 | A8、B10 | 页面、命令行 |
| `UsageLog`（含空实现） | A9 | A9 已落地；A7 接入 | 入口层、同步 |
| `UserTracking`、`UndoToken`、`TrackingRepository`、`ReviewProgress` | B1 | B1 已落地领域对象与内存假实现；B2 SQLite 仓储；B5 状态判定 | 服务、页面、命令行 |
| `TrackingService`、`ReviewRow`、`ReviewService`（协议与假实现） | B12 | B12 已落地协议与内存假实现；B2 SQLite 服务与撤销令牌；B7 已落地筛选、大改动与本地标记；B13 只读待我检视页；B14 待我检视页本地标记 | 服务、页面、命令行 |
| `RelevanceSignal`、`RelevanceContext` | C3 | C3 已落地。评估我的开放 PR 的同文件信号时，调用方必须填按条目的 `my_open_pr_files`，缺省失败 | 收件箱、诊断 |
| `InboxSource`、`InboxService` | C5 | C5 已落地接口、聚合与四个来源；首页来源由 `app.py` 注入 | 收件箱、命令行 |
| `DetailService` | C7 | C7 已落地详情服务 | 详情页 |
| `DiagnosisService` | C11 | C11 | 诊断页 |
| `SearchService` | C15 | C15 | 顶部搜索、命令行、模糊搜索 |
| `ModelClient`、`ItemSummaryService`、`FuzzySearchService` | C16–C18 | C16–C18 | 列表、详情页、搜索 |

## 通用约定

- 接口一律同步调用。所有时间都是带时区的 UTC；值对象在创建时归一到 UTC，拒绝 naive 时间。`Clock.now()` 必须返回 UTC。
- 跨模块传递的数据不可变：集合用 `tuple`、`frozenset`，映射在构造时复制为 `MappingProxyType`，调用方事后修改原字典不影响已构造对象。状态变更方法返回新实例。
- 区分三种「没有」：分块数据为 `None` 表示尚未获取；空集合表示确认没有；`UNKNOWN` 表示平台暂时无法判断。其余字段的 `None` 含义：`closed_at` 表示仍开放，`head_sha`、`commit_sha` 表示没有对应的提交，`url`、`total_count` 表示平台未提供，`author`、`actor` 表示账号已删除。`Summary.is_private` 为 `UNKNOWN` 时按私有处理。
- 列表查询无结果时返回空序列。按标识取单个对象时，仓储返回 `None`，服务抛 `NotFoundError`。例外：`TrackingRepository.get` 没有记录时返回默认值；`DiagnosisService.diagnose` 用 `found=False` 表示未找到。
- 平台错误统一转换为 `WorkbenchError` 的子类，不向上泄露子进程或 HTTP 异常。
- 分页游标对调用方不透明。`authored`、`search`、`updated_in_repo` 至少返回 `SUMMARY`。
- 领域层和服务层只返回稳定代码（`Reason.code`、`status`、`error_code`），显示文案由入口层翻译。
- 写入接口必须幂等。`WorkItemRepository.forget` 只清缓存与索引，绝不删除 `UserTracking` 等个人数据。
- `TrackingService.undo` 的服务端令牌有效期 15 分钟。过期、不存在或归属不符时失败，且不消耗他人令牌；同一令牌在有效期内由原归属者重复撤销视为成功。
- 文件和检查块跟随头提交。头提交变化后旧块保留，且不覆盖与新头提交对应的块，读取时按尚未获取处理；`find_open_by_files` 不使用落后头提交的文件索引。其余块按 `fetched_at` 合并。同一头提交下的检查、评审、活动刷新条件见 [sync](specs/sync.md)。过期判断只用已存的平台 `updated_at` 与块上的 UTC `fetched_at`；本机时钟回拨时允许多重取，不得漏取。`ItemFilter.stale_parts` 与 `stale_before` 一起筛过期块，`outdated_parts` 筛摘要已更新但块未重取的条目。
- `Checks.with_previous` 由应用层（`SyncService`）在 `apply` 前读取已有 `Checks` 并调用，仓储层不做业务判断。`inbox_dismissed_while_draft` 的自动解除在读取时由 `is_visible` 判定，不依赖同步时的额外处理。
- `ItemRef` 包含 `kind`，兼容 PR/MR 与 Issue 编号独立的代码平台。
- `Links` 写入独立有向边，查询时双向检索，不要求对端条目已存在缓存。
- 平台只返回「未找到」时，条目归入 `inaccessible`；只有确认已删除或转移后才归入 `gone`。
- `ForgeGateway.search` 走 GraphQL `search`。搜索消耗的点数计入 `cost`；`search_requests` 只记调用次数，含重试。
- `cost` 计主限流（GraphQL 点数或 REST 次数），由各批汇总进 `SyncStatus`。搜索请求次数另记入 `SyncStatus.search_requests`。

## 同步一轮的约定

1. 每轮开始先校验 `ForgeGateway.current_account()` 与当前 `Viewer.me` 一致；不一致时暂停同步并记录错误码提示用户。
2. 新一轮生成 `run_id` 并记录 `run_started_at`；续传时沿用原值。增量来源由 `SyncService` 将 `watermark` 回退 10 分钟后作为 `since` 传入；批次内条目全部早于 `since` 时本轮结束，不要求翻到末尾。
3. 循环调用 `next_batch`。每批按序执行：
   - 对携带 `CHECKS` 的补丁，先读仓储中已有 `Checks` 并调用 `Checks.with_previous` 计算终态翻转，再调用 `apply`；
   - 增量来源调用 `add_to_scope`，全量来源调用 `stage_scope_members`；
   - 仅对确认删除或转移的 `gone` 调用 `forget`；对 `inaccessible` 保留本地缓存并记录告警，绝不 `forget`；
   - 保存 `resume_cursor` 与实时进度。
4. 遇到 `CursorExpiredError` 时清除断点并重启本轮。
5. 全部完成后，全量来源调用 `commit_scope_run`，用其返回的消失成员进入详情刷新，再把 `watermark` 推进为 `run_started_at` 并清除断点。同步水位和状态按 `owner_id` 分开保存。
6. 全部来源结束后运行一次 `DETAIL_REFRESH`：对 [sync](specs/sync.md) 所列范围，按该页的过期条件、消失成员复核和优先级选出要补的块，在单轮消耗预算内用 `fetch` 补取。

## 尚未覆盖

- 通知接口（GitHub Notifications API）作为补充信号。
- `SearchService`、`ModelClient`、`ItemSummaryService`、`FuzzySearchService` 在 C15–C18 实现时直接写入正式代码并更新本文。
- 每日对账（C10）调用的专用调度入口，在 C10 实现时补入 `SyncService`。
- 阻塞原因的代码见 my-prs 规格的代码列，范围名见 `ScopeName`；错误码清单由各实现任务在代码中集中登记。

## 变更

定稿后修改接口须遵守 [协作约定](collaboration.md#接口变更)，并同时更新假实现和契约测试。
