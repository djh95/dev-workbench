# 模块接口（草案 v0）

个人核心阶段（M1–M3）的接口定义在 [`contracts/core_v0.py`](../contracts/core_v0.py)。
评审通过后，由下表的任务拆入正式代码，并补齐假实现与契约测试，随后删除草案文件。
M4 以后的接口在对应关口通过后再定义。

## 接口归属

| 接口 | 定义 | 实现 | 主要使用方 |
|---|---|---|---|
| 值对象、分块数据、`WorkItem`、`Issue` | F2、C1 | 同左 | 全部 |
| `Viewer`、`RepoPolicy`、`RepositoryCatalog` | F3 | F3、F5 | 规则与服务 |
| `ForgeGateway` | F4 | A1、A2、B3、C2 | 同步 |
| `WorkItemRepository`、`SyncStateRepository` | F4 | A3 | 同步与服务 |
| `UserTracking`、`TrackingRepository` | B1 | B1、B2 | 服务 |
| `SyncScope` | A5 | A5、B4、C2 | 同步调度 |
| `BlockerRule`、`ReviewProgress`、`RelevanceSignal` | F4 | A4、B5、C3 | 领域逻辑 |
| `InboxSource` | C5 | C5 | 收件箱 |
| 各查询服务 | F7 | A6、B7、C5、C7、C11 | 页面、命令行 |
| `HandoffService` | A8 | A8、B10 | 页面 |
| `TrackingService` | B7 | B7、C6 | 页面 |
| `SyncService` | F7 | A5、B8 | 页面、命令行 |
| `UsageLog` | A9 | A9 | 入口层、同步 |
| `Page` | F6 | 各页面 | `app.py` |

## 通用约定

- 接口一律同步调用。所有时间都是带时区的 UTC。
- 跨模块传递的数据不可变，集合用 `tuple`、`frozenset`。状态变更方法返回新实例。
- 区分三种「没有」：分块数据为 `None` 表示尚未获取；空集合表示确认没有；`UNKNOWN` 表示平台暂时无法判断。其他字段的 `None` 见字段注释。
- 列表查询无结果时返回空序列。按标识取单个对象时，仓储返回 `None`，服务抛 `NotFoundError`。
- 平台错误统一转换为 `WorkbenchError` 的子类，不向上泄露子进程或 HTTP 异常。
- 分页游标对调用方不透明。`authored`、`search`、`updated_in_repo` 至少返回 `SUMMARY`。
- 领域层和服务层只返回稳定代码（`Reason.code`、`status`、`error_code`），显示文案由入口层翻译。
- 写入接口必须幂等。

## 同步一轮的约定

1. 新一轮记录 `run_started_at`；续传时沿用原值和 `seen_in_run`。
2. 循环调用 `next_batch`。每批先 `apply` 数据，再保存 `resume_cursor`。
3. 全部完成后，全量型来源调用 `set_scope`，再把 `watermark` 设为 `run_started_at` 并清除断点。

## 与现有设计的差异（待评审）

- `Viewer` 覆盖该用户的全部仓库，因为收件箱跨仓库。`User` 和 `UserRepository` 推迟到需要角色和能力时再引入。
- `ForgeGateway` 返回分块数据 `ItemPatch`，由仓储合成实体，以支持分块写入。
- `PullRequest.blockers` 额外接收规则列表和仓库约定。
- `CommitSha`、`FilePath` 暂用字符串。
- 实体用不可变数据类表示，行为方法返回新实例。

## 尚未覆盖

- 每日对账的专用入口（C10）和未命中路径的文件列表清理。
- 通知接口作为补充信号。
- 收件箱规格里的「首次启动引导选择负责模块」在 M3 没有对应任务。
- 状态码和错误码的完整清单，由各实现任务在代码中登记。

## 变更

定稿后修改接口须遵守 [协作约定](collaboration.md#接口变更)，并同时更新假实现和契约测试。
