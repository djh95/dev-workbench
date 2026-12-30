# 基础与我的 PR（M0–M1）

领取规则见 [总览](../tasks.md)。主要规格：[my-prs](../specs/my-prs.md)，接口草案见 [interfaces](../interfaces.md)，其余以 [README](../../README.md) 列出的对应规格为准。

| 编号 | 任务 | 依赖 | 天 | 完成标准 |
|---|---|---|---|---|
| T0 | 评审并优化现有需求、方案设计、任务拆分和协作流程 | — | 1 | 负责人在 Issue 中回复确认完成 |
| P1 | 按最近活动确认推荐仓库、关注路径、关键词，并记录 3 天巡检耗时基线 | T0 | 0.5 | 配置样例内容经负责人确认 |
| P2 | 标注约 20 条真实样例 | P1 | 0.5 | 每条有链接、期望结论和理由 |
| P3 | 用页面草图（依据 [community](../specs/community.md) 草案和各规格的界面一节绘制）访谈 1–2 位 Maintainer | T0 | 0.5 | 记录现状做法、最想要的功能和是否愿意试用 |
| F1 | 工程骨架与检查命令 | T0 | 0.5 | 按 [代码风格](../style.md) 配置工具，一条命令跑完格式、类型、测试、分层检查；CI 同样执行；含文档检查脚本，校验任务表与路线图的数字、依赖图、文档行数和链接 |
| F2 | 核心值对象（含 CommitSha、ItemRef）与 WorkItem、PullRequest、Activity | F1 | 1 | 不变量与 Checks 终态翻转有单测；ItemRef 含类型且唯一；未知值可表达；枚举与值对象齐全（含 `IssueType`、`ScopeName`、`Mention`） |
| F3 | Viewer、RepoPolicy、RepositoryCatalog 与 BlockerRule 接口 | F2 | 0.5 | Viewer 能判断账号归属（含别名）和路径命中；RepoPolicy 能识别机器人；`WorkItem` 的 `involves`、`last_mention`、`last_human_activity` 有测试 |
| F4 | ForgeGateway、仓储接口（WorkItem/SyncState）、Clock、假实现与契约测试 | F3 | 1 | 假实现通过契约测试 |
| F5 | 配置加载与 SQLite 迁移 | F1 | 0.5 | 空库可升级；支持非连续迁移编号；错误配置给出明确提示；连接按线程隔离并配 WAL/busy_timeout/foreign_keys/BEGIN IMMEDIATE |
| F6 | Page 挂载约定、公共布局、按页文案表（M1 先中文）、安全中间件 | F1 | 1 | 非法 Host 和缺 CSRF 的请求被拒；一次性登录码换取持久化签名会话，401 引导 open |
| F7 | 组装入口、SessionService、MyPullRequestsService 协议与假实现、单实例锁与 run/open 命令 | F4, F5, F6 | 0.5 | 用假数据能启动；由配置构建 RepositoryCatalog；重复启动不会产生第二个实例 |
| A1 | GitHub 客户端：认证、账号解析、CODEOWNERS、分页、主/二级限流、错误分类 | F4 | 1 | 覆盖限流、超时缩批、游标过期和认证失败；区分 gone 与 inaccessible；`fetch` 能按块取回 PR 的文件、检查、评审和活动；文件列表截断时 `Files.complete=False`，续页由 B3 补齐；搜索次数含重试写入 `Batch.search_requests`；附重型 PR 压测脚本与脱敏样本 |
| A2 | 拉取我创建的 PR（支持别名账号）并映射为领域对象 | A1 | 1 | 通过 ForgeGateway（PR）契约测试；列表映射使用 A1 的客户端 |
| A3 | WorkItem 与 SyncState 的 SQLite 仓储（分块写入与索引表） | F4, F5 | 1 | 通过契约测试；浅数据不覆盖详情；头提交变化后文件列表和检查按尚未获取返回；`find_open_by_files` 不用落后头提交的文件；建 item_files/item_links 索引表；支持按块加载、全量暂存与清理 |
| A4 | 阻塞规则 BlockerRule 全套 | F3 | 1 | 规格表每行至少一个表驱动用例（含草稿与未知合并状态） |
| A5 | 同步服务（SyncService）与 SyncScope 框架 | F4 | 1 | 重复同步幂等；apply 前调用 Checks.with_previous；单路失败隔离；账号切换暂停提示；inaccessible 保留缓存；断点续传与游标过期重启；把各批 `search_requests` 汇总进 `SyncStatus`；各来源结束后触发详情刷新 |
| A6 | 我的 PR 服务（MyPullRequestsService）与页面 | F7, A4 | 1 | 用假数据端到端渲染，非草稿排在草稿之前，排序符合规格 |
| A8 | 「推进我的 PR」交接模板（HandoffService）与只读命令行 | A4, F7 | 1 | 只读打开本地库，经 MyPullRequestsService 输出 JSON；后台实例运行时不执行 run_once；模板含头提交与安全提醒 |
| A9 | 本机使用指标记录（UsageLog 接口、空实现与 SQLite 实现） | F4, F5 | 0.5 | 能导出访问天数、同步延迟、噪声与处理耗时指标，数据不出本机 |
| A10 | 「详情刷新」同步范围 | A1, A2, A3, A5 | 1 | 按 [sync](../specs/sync.md) 的过期条件补取已发现条目；M1 先覆盖我创建的 PR，后续来源接入后纳入该页范围；同一头提交下检查完成、新评论和新评审能在下一轮出现；单轮消耗不超过预算 |
| A7 | M1 集成与真实数据核对 | A2, A3, A5, A6, A10, P2, A8, A9 | 0.5 | 接通 SyncService 与 UsageLog；真实 PR 结论与 P2 人工判断一致；CLI 与页面输出一致；只读冒烟通过 |

合计约 16.5 人日。
