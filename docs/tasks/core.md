# 基础与我的 PR（M0–M1）

领取规则见 [总览](../tasks.md)。主要规格：[my-prs](../specs/my-prs.md)、[sessions](../specs/sessions.md)，接口草案见 [interfaces](../interfaces.md)，其余以 [README](../../README.md) 列出的对应规格为准。

| 编号 | 任务 | 依赖 | 天 | 完成标准 |
|---|---|---|---|---|
| T0 | 评审并优化现有需求、方案设计、任务拆分和协作流程 | — | 1 | 负责人在 Issue 中回复确认完成 |
| P4 | 记录 3 天巡检耗时基线 | T0 | 0.5 | 按 [setup](../specs/setup.md) 规则从本机账号勾选确认关注范围后，记下连续 3 个工作日的巡检耗时，供关口一对照 |
| P2 | 标注约 20 条真实样例 | T0 | 0.5 | 按 [setup](../specs/setup.md) 规则从本机账号勾选确认关注范围后，标注约 20 条真实样例，每条有链接、期望结论和理由 |
| P3 | 用页面草图（依据 [community](../specs/community.md) 草案和各规格的界面一节绘制）访谈 1–2 位 Maintainer | T0 | 0.5 | 记录现状做法、最想要的功能和是否愿意试用 |
| F1 | 工程骨架与检查命令 | T0 | 1 | 按 [代码风格](../style.md) 配置工具，一条命令跑完格式、类型、测试、分层检查；CI 在 ubuntu-latest 与 windows-latest 同样执行单元测试；合入后把该 CI 设为 `main` 的必需检查，`main` 不要求另一人批准，并打开管理员也必须遵守保护；含文档检查脚本，校验任务表与路线图的数字、依赖图、文档行数和链接 |
| F8 | 核心值对象、枚举与错误 | F1 | 0.5 | 不变量有单测；ItemRef 含类型且唯一，编号拒绝布尔值；CommitSha 归一为小写；RepoRef、Account 拒绝空段和以 `-` 开头的段，登录名拒绝空白和 `/`；时间必须带时区并归一为 UTC；未知值可表达；枚举与值对象齐全（含 `IssueType`、`ScopeName`、`Mention`、`Reason`）；含错误类型 |
| F9 | 分块数据与 Checks 终态翻转 | F8 | 0.5 | 落地分块数据，含 `Summary`、`Files`、`Checks`、`Reviews`、`Activities`、`Links`、`ItemPatch`；`Activity` 作为分块记录随 `Activities` 落地；Checks 终态翻转有单测；`Summary.is_private` 未知可表达；时间必须带时区并归一为 UTC |
| F2 | WorkItem、PullRequest、Activity | F9 | 0.5 | 落地 `WorkItem`、`PullRequest`，并把活动挂到实体上；分块为 `None` 表示尚未获取；`Activity` 时间带时区并归一为 UTC；`involves`、`last_mention`、`last_human_activity` 留给 F3 |
| F3 | Viewer、RepoPolicy、RepositoryCatalog 与 BlockerRule 接口 | F2 | 0.5 | Viewer 能判断账号归属（含别名）和路径命中；RepoPolicy 能识别机器人；`WorkItem` 的 `involves`、`last_mention`、`last_human_activity` 有测试 |
| F4 | ForgeGateway、仓储接口（WorkItem/SyncState）、Clock 及配套类型 | F3 | 0.5 | 接口可导入；类型不变量有测试；草案对应段改为从包导入 |
| F10 | WorkItemRepository、SyncStateRepository、Clock 的内存假实现与契约测试 | F4 | 0.5 | 假实现通过契约测试；`Clock.now` 返回 UTC；`SyncState` 按 `owner_id` 分开；`commit_scope_run` 返回消失成员 |
| F11 | ForgeGateway 假实现与契约测试 | F4 | 0.5 | 假实现通过契约测试；不实现 A1 真实客户端 |
| F5 | 配置加载与 SQLite 迁移 | F1 | 0.5 | 空库可升级；用标准库实现支持非连续编号的迁移器；列出本机 TOML 配置键、类型和默认值，未知键被拒绝并提示；错误配置给出明确提示；连接按线程隔离并配 WAL/busy_timeout/foreign_keys/BEGIN IMMEDIATE；只读打开 WAL 库的方式按 [handoff](../specs/handoff.md)。会话相关键在 A12 补入 |
| F6 | Page 挂载约定、公共布局、按页文案表（M1 先中文）、安全中间件 | F1 | 1 | 非法 Host 和缺 CSRF 的请求被拒；一次性登录码换取持久化签名会话，401 引导 open；会话密钥在 POSIX 上为 `0600`，在 Windows 上仅当前用户可读 |
| F7 | 组装入口、SessionService、MyPullRequestsService 协议与假实现、单实例锁与 run/open 命令 | F10, F11, F5, F6 | 0.5 | 用假数据能启动；由配置构建 RepositoryCatalog；重复启动不会产生第二个实例 |
| A1 | GitHub 客户端：认证、账号解析、CODEOWNERS、分页、主/二级限流、错误分类 | F11 | 1.5 | 覆盖限流、超时缩批、游标过期和认证失败；区分 gone 与 inaccessible；搜索走 GraphQL，点数计入 `cost`，次数含重试写入 `Batch.search_requests`；触及 1000 条上限可观察 |
| A11 | ForgeGateway.fetch：按块取回 PR 的文件、检查、评审和活动 | A1 | 1.5 | `fetch` 按请求块返回补丁；文件列表截断时 `Files.complete=False`，续页由 B3 补齐；附重型 PR 压测脚本与脱敏样本 |
| A2 | 拉取我创建的 PR（支持别名账号）并映射为领域对象 | A1, A11 | 1 | 通过 ForgeGateway（PR）契约测试；列表映射使用 A1 的客户端 |
| A3 | WorkItem SQLite 写入与读取 | F10, F5 | 0.5 | `apply` / `get` / `stamps` / `forget` 通过契约测试；浅数据不覆盖详情；头提交变化后文件列表和检查按尚未获取返回 |
| A15 | WorkItem SQLite 查询与清理 | A3 | 0.5 | 通过契约测试；支持按块加载；`ItemFilter` 能筛缺块、检查进行中、可合并状态未知、过期块和摘要已更新但块未重取的条目；`purge_closed` / `purge_stale_files` 不删个人数据 |
| A17 | WorkItem SQLite 索引、范围成员与提交 | A15 | 0.5 | 通过契约测试；`find_open_by_files` 不用落后头提交的文件；建 item_files/item_links 索引表；`commit_scope_run` 返回消失成员 |
| A16 | SyncState SQLite 仓储 | F5 | 0.5 | 通过契约测试；水位和状态按 `owner_id` 分开 |
| A4 | 阻塞规则 BlockerRule 全套 | F3 | 1 | 规格表每行至少一个表驱动用例（含草稿、未知合并状态和分块为 `None` 时的同步中降级） |
| A5 | 同步服务（SyncService）与 SyncScope 框架 | F10, F11 | 1 | 重复同步幂等；apply 前调用 Checks.with_previous；单路失败隔离；账号切换暂停提示；inaccessible 保留缓存；断点续传与游标过期重启；把各批 `cost` 与 `search_requests` 汇总进 `SyncStatus`；`commit_scope_run` 返回的消失成员进入详情刷新；各来源结束后触发详情刷新 |
| A6 | 我的 PR 服务（MyPullRequestsService）与页面 | F7, A4 | 1 | 用假数据端到端渲染，非草稿排在草稿之前，排序符合规格；支持顶层筛选（需要我做/等别人）与动作细筛（改代码及子项、待验证、找人检视/催办、找人合入）；缺块时显示同步中 |
| A12 | AgentSession、仓储与仓库前缀 prompt | A3, F5, F7 | 1.5 | 每个条目一个当前会话；关闭后再打开恢复同一会话 ID；前缀 prompt 可保存；会话端口写入接口草案 |
| A13 | 检测并拉起本机 CLI 与编辑器入口 | A8, A12 | 1 | 已安装入口可创建或恢复；Cursor 编辑器与 Cursor CLI 分开绑定；未安装的不出现 |
| A18 | 条目会话服务 | A13 | 0.5 | 选用顺序为已绑定入口 → 仓库覆盖 → 默认入口 → 只装一个则用它；按 ID 恢复失败时按 [sessions](../specs/sessions.md) 降级；私有或可见性未知仓库未允许时不把内容交给外部模型 |
| A14 | 条目会话菜单用例 | A13, A18 | 0.5 | 创建新会话、用其他工具创建或继续、查看历史、切换确认符合 [sessions](../specs/sessions.md)；切换或新开时交出上一会话本机地址；旧会话记录保留；每个条目同时只有一个当前会话 |
| A19 | 我的 PR 页打开当前会话 | A6, A14 | 0.5 | 主按钮打开或恢复当前会话；处理选用入口、登记工作目录、绑定工具卸载后重选、切换确认、关掉旧会话后继续打开；行为符合 [sessions](../specs/sessions.md)；页面只通过应用服务；改状态用 POST，并校验 Origin 和 CSRF |
| A20 | 我的 PR 页 `…` 菜单 | A19 | 0.5 | 创建新会话、用其他工具创建或继续、查看和恢复历史，行为符合 [sessions](../specs/sessions.md)；页面只通过应用服务；改状态用 POST，并校验 Origin 和 CSRF |
| A8 | 「推进我的 PR」交接模板（HandoffService）与只读命令行 | A4, A6, A3, A15, F7 | 1 | 按 [handoff](../specs/handoff.md) 只读打开本地库，经 MyPullRequestsService 输出 JSON 并支持与页面一致的筛选参数；后台实例运行时不执行 run_once；模板含头提交与安全提醒 |
| A9 | 本机使用指标记录（UsageLog 接口、空实现与 SQLite 实现） | F4, F5 | 0.5 | 能导出访问天数、同步延迟、噪声与处理耗时指标，数据不出本机；噪声按 [overview](../overview.md#成功标准) 的分母计算 |
| A10 | 「详情刷新」同步范围 | A11, A2, A3, A15, A17, A16, A5 | 1 | 按 [sync](../specs/sync.md) 的过期条件、15 分钟 TTL、消失成员复核和优先级补取；M1 先覆盖我创建的 PR，后续来源接入后纳入该页范围；同一头提交下检查完成、冲突变化、新评论和新评审能在下一轮或 TTL 到期后出现；单轮不超过 100 条或 50 点 |
| A7 | M1 集成与真实数据核对 | A2, A3, A15, A17, A16, A5, A6, A10, A12, A13, A18, A14, A19, A20, P2, A8, A9 | 0.5 | 接通 SyncService 与 UsageLog；真实 PR 结论与 P2 人工判断一致；CLI 与页面输出一致；只读冒烟通过；我的 PR 可打开并恢复会话 |

合计约 25.5 人日。
