# 模块接口（草案 v0）

个人核心阶段（M1–M3）的接口定义在 [`contracts/core_v0.py`](../contracts/core_v0.py)。
评审通过后，由下表任务按里程碑拆入正式代码并补齐假实现与契约测试，随后删除草案文件。
M4 以后的接口在对应关口通过后再定义。

## 接口归属

| 接口 | 定义 | 实现 | 主要使用方 |
|---|---|---|---|
| 值对象（含 `CommitSha`、`ItemRef`）、分块数据、`WorkItem`、`PullRequest` | F2 | F2 | 全部 |
| `Issue` | C1 | C1 | M3 同步、规则与服务 |
| `Viewer`、`RepoPolicy`、`RepositoryCatalog`、`BlockerRule` | F3 | F3、F7、A4 | 规则与服务 |
| `ForgeGateway` | F4 | A1、A2、B3、C2 | 同步 |
| `WorkItemRepository`、`SyncStateRepository`、`Clock` | F4 | A3、F4 | 同步与服务 |
| `Page`（含 `required_capability`） | F6 | 各页面 | `app.py` |
| `SessionService`、`MyPullRequestsService`（协议与假实现） | F7 | F7、A6 | 页面、命令行 |
| `SyncScope`、`SyncService` | A5 | A5、B4、B8、C2 | 同步调度、页面、命令行 |
| `HandoffService` | A8 | A8、B10 | 页面、命令行 |
| `UsageLog`（含空实现） | A9 | A9（A7 接入） | 入口层、同步 |
| `UserTracking`、`TrackingRepository`、`TrackingService`、`ReviewProgress`、`ReviewService`（协议与假实现） | B1 | B1、B2、B5、B7 | 服务、页面、命令行 |
| `RelevanceSignal`、`RelevanceContext` | C3 | C3 | 收件箱、诊断 |
| `InboxSource`、`InboxService` | C5 | C5 | 收件箱、命令行 |
| `DetailService` | C7 | C7 | 详情页 |
| `DiagnosisService` | C11 | C11 | 诊断页 |

## 通用约定

- 接口一律同步调用。所有时间都是带时区的 UTC。
- 跨模块传递的数据不可变，集合用 `tuple`、`frozenset`。状态变更方法返回新实例。
- 区分三种「没有」：分块数据为 `None` 表示尚未获取；空集合表示确认没有；`UNKNOWN` 表示平台暂时无法判断。其他字段的 `None` 见字段注释。
- 列表查询无结果时返回空序列。按标识取单个对象时，仓储返回 `None`，服务抛 `NotFoundError`。
- 平台错误统一转换为 `WorkbenchError` 的子类，不向上泄露子进程或 HTTP 异常。
- 分页游标对调用方不透明。`authored`、`search`、`updated_in_repo` 至少返回 `SUMMARY`。
- 领域层和服务层只返回稳定代码（`Reason.code`、`status`、`error_code`），显示文案由入口层翻译。
- 写入接口必须幂等。`WorkItemRepository.forget` 只清缓存与索引，绝不删除 `UserTracking` 等个人数据。
- `Checks.with_previous` 由应用层（`SyncService`）在 `apply` 前读取已有 `Checks` 并调用，仓储层不做业务判断。
- `ItemRef` 包含 `kind`，兼容 PR/MR 与 Issue 编号独立的代码平台。
- `Links` 写入独立有向边，查询时双向检索，不要求对端条目已存在缓存。

## 同步一轮的约定

1. 每轮开始先校验 `ForgeGateway.current_account()` 与当前 `Viewer.me` 一致；不一致时暂停同步并记录错误码提示用户。
2. 新一轮生成 `run_id` 并记录 `run_started_at`；续传时沿用原值。增量来源由 `SyncService` 将 `watermark` 回退 10 分钟后作为 `since` 传入。
3. 循环调用 `next_batch`。每批按序执行：
   - 对携带 `CHECKS` 的补丁，先读仓储中已有 `Checks` 并调用 `Checks.with_previous` 计算终态翻转，再调用 `apply`；
   - 增量来源调用 `add_to_scope`，全量来源调用 `stage_scope_members`；
   - 仅对确认删除或转移的 `gone` 调用 `forget`；对无权访问的 `inaccessible` 保留本地缓存并记录告警，绝不 `forget`；
   - 保存 `resume_cursor` 与实时进度。
4. 遇到 `CursorExpiredError` 时清除断点并重启本轮。
5. 全部完成后，全量来源调用 `commit_scope_run`，再把 `watermark` 推进为 `run_started_at` 并清除断点。

## 尚未覆盖

- 通知接口（GitHub Notifications API）作为补充信号。
- 每日对账（C10）调用的专用调度入口，在 C10 实现时补入 `SyncService`。
- 状态码和错误码的完整清单，由各实现任务在代码中集中登记。

## 变更

定稿后修改接口须遵守 [协作约定](collaboration.md#接口变更)，并同时更新假实现和契约测试。
