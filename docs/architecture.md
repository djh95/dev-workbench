# 架构

每人电脑上运行一个本地 Python 进程，提供网页、命令行和后台同步。没有中心服务器，实例之间只通过代码平台和社交软件协作。

## 分层

```text
pages/ cli/ 入口层      路由、视图模型、模板、命令
   | 调用
services/   应用层      用例、确认流程、事务、同步编排
   | 调用
domain/     领域层      实体、值对象、策略、接口
   ^ 实现接口
infra/      基础设施层  数据库、平台适配、外部服务
```

| 层 | 负责 | 不负责 |
|---|---|---|
| 入口层 | 输入输出、页面组装、导航 | 业务判断、SQL、调用平台 |
| 应用层 | 一个用例一个入口：检查能力、取实体、调用实体行为、保存 | 具体业务规则、HTML |
| 领域层 | 业务状态与规则，定义自己需要的外部接口 | I/O、框架、平台字段 |
| 基础设施层 | 实现领域层定义的接口 | 业务判断 |

依赖方向：`pages/cli → services → domain ← infra`。
领域层不依赖任何其他层。`app.py` 是唯一的组装点，负责创建对象并注入依赖。
导入检查工具强制执行这些规则。

## 目录

包装路径是 `src/dev_workbench/`。导入名是 `dev_workbench`。包内模块如下：

```text
dev_workbench/
  app.py                 组装对象、挂载页面
  pages/
    base.py              Page 基类、导航
    components/          公共布局与组件
    my_prs/              routes、view_model、templates
    review_queue/
    inbox/
  cli/                   命令行
  services/
    session.py  sync.py  my_prs.py  review.py  tracking.py  inbox.py
    detail.py  diagnosis.py  handoff.py  item_session.py
    item_session_support.py  search.py  assist.py
    access.py（M4）  notify.py（M6）
  domain/
    shared/              值对象、错误
    code/                WorkItem、PullRequest、Issue、RepoPolicy
    people/              Viewer（M4 补 User、Role、Capability）
    tracking/            UserTracking、ReviewProgress、AgentSession
    community/           Module、TriageBoard（M5）
    notify/              Notification、Delivery、AccountLink（M6）
    ports.py             仓储与平台接口
  infra/
    db/                  仓储实现
    forges/github/       平台适配与对象映射
    agents/              本机编码代理的检测、创建与恢复
    models/              只读模型客户端（M3 先接 GitHub Models）
    channels/            通知渠道实现
migrations/
tests/
```

目录随功能增长再建。

## 页面层隔离

- 每个功能页面是独立包，继承 `Page`，声明路径、标题、所需能力和路由。
- 页面包之间不互相导入，公共部分放 `components/`。
- 页面只通过应用服务取数据，用自己的视图模型渲染，模板不直接接触实体。
- 界面文案按页面包分文件集中管理，避免多页面并行改同一文件，也便于切换语言。
- 首页需要多个来源的卡片时，各来源实现同一个 `InboxSource` 接口，由 `app.py` 注入。

## 一次请求

```text
ReviewQueuePage → ReviewService.queue(viewer)
  → 能力检查（M4 起按 Page.required_capability 控制）
  → WorkItemRepository.query(ItemFilter(...), parts={FILES, CHECKS, REVIEWS, ACTIVITIES})
  → ReviewProgress.of(pr, viewer, tracking, policy, now, previous=..., scopes=...)
  → ReviewQueueViewModel → 模板渲染
```

## 扩展点

| 变化 | 扩展方式 | 不应改动 |
|---|---|---|
| 新页面 | 新增 `Page` 子类并挂载 | 其他页面 |
| 新用例 | 新增应用服务方法 | 页面公共框架 |
| 新判断规则 | 新增策略对象，加入策略列表 | 调用方 |
| 新实体类型 | 新增 `WorkItem` 子类及映射 | 只依赖基类的代码 |
| 新平台 | 实现 `ForgeGateway` | 领域层及以上 |
| 新同步范围 | 新增 `SyncScope` 子类 | 同步调度器 |
| 新的可筛选字段 | 登记到 `FieldCatalog` | 视图引擎 |
| 新配置来源或备份位置 | 实现 `ConfigSource` 或 `BackupStore` | 调用方 |
| 新通知渠道 | 实现 `NotificationChannel` | 调用方 |
| 新的本机代理入口 | 实现 `LocalAgent` | 会话绑定与页面 |
| 新的只读模型通道 | 实现 `ModelClient` | 摘要与模糊搜索服务 |
| 新角色 | 组合已有能力 | 检查权限的代码 |

领域对象的设计见 [domain](domain.md)。

## 数据

| 类别 | 例子 | 处理 |
|---|---|---|
| 缓存 | 条目、活动、文件、同步游标、派生状态 | 结构变化时直接重建 |
| 个人数据 | 已读、延后、关注、视图、偏好 | 需要迁移；可备份 |
| 本机记录 | 账号关联、投递记录、使用指标 | 需要迁移；不上传 |
| 配置 | 仓库、模块、渠道 | 仓库外的 TOML 文件 |

备份范围以 [storage-sync](specs/storage-sync.md) 为准。个人数据按账号区分。

派生状态（阻塞原因、检视状态）在个人核心阶段读取时计算；为满足大仓库（上万开放 PR）下首页 1 秒内响应，仓储查询支持按分块裁剪加载，并为文件路径和关联关系建立索引。
进入社区看板或自定义视图阶段后，在数据或个人状态变化时重算并存为带规则版本的缓存。

## 运行

- 每个数据目录只允许一个后台实例，用文件锁保证；重复启动时直接打开已有实例。
- 使用固定的默认端口，被占用时提示。
- 同步在后台线程执行，与 Web 请求并发访问数据库；连接不跨线程共享，写库用短事务且不在事务内等待网络，避免并发锁冲突。
- 页面只读本地数据，首页目标 1 秒内。
