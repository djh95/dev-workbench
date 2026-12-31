# dev-workbench

在本机运行的开源研发工作台。首先服务于在大型仓库中贡献代码、关注特定模块的开发者：我的 PR 卡在哪、哪些 PR 该我看、谁在等我回复。后续扩展到 Maintainer 和管理者的社区分诊。

当前状态：只有设计文档，尚未开始实现。下一步见 [docs/tasks.md](docs/tasks.md)。

## 文档

| 文档 | 内容 |
|---|---|
| [overview](docs/overview.md) | 目标、范围、成功标准、不做清单 |
| [roadmap](docs/roadmap.md) | 里程碑、工期、产物、继续或停止的条件 |
| [tasks](docs/tasks.md) | 任务拆分、依赖与领取方式 |
| [collaboration](docs/collaboration.md) | 人与 Agent 之间的沟通约定 |
| [start](docs/agents/start.md) / [lead](docs/agents/lead.md) / [worker](docs/agents/worker.md) / [dispatch](docs/agents/dispatch.md) | 启动提示词、主 Agent、执行 Agent、派发认领与审查 |
| [style](docs/style.md) | 代码风格与工具 |
| [architecture](docs/architecture.md) | 分层、页面隔离、扩展点 |
| [domain](docs/domain.md) | 领域对象与接口 |
| [interfaces](docs/interfaces.md) | 模块间接口草案 |
| [security](docs/security.md) | 安全与数据边界 |
| [decisions](docs/decisions.md) | 关键决策 |
| [reuse](docs/reuse.md) | 可直接依赖的库、可改写的开源代码、必须自写的部分 |
| [AGENTS.md](AGENTS.md) | 给编码代理的约束 |

功能规格在 [docs/specs/](docs/specs/)：

- [sync](docs/specs/sync.md)：同步
- [my-prs](docs/specs/my-prs.md)：我的 PR
- [review-queue](docs/specs/review-queue.md)：待我检视
- [inbox](docs/specs/inbox.md)：收件箱、相关条目、关联列表
- [handoff](docs/specs/handoff.md)：交给代理与命令行
- [sessions](docs/specs/sessions.md)：按条目打开本机会话
- [views](docs/specs/views.md)：自定义视图
- [setup](docs/specs/setup.md)：安装与首次向导
- [storage-sync](docs/specs/storage-sync.md)：配置共享与备份
- [access](docs/specs/access.md)：身份与角色
- [community](docs/specs/community.md)：社区管理（草案）
- [notifications](docs/specs/notifications.md)：通知渠道
- [account-links](docs/specs/account-links.md)：GitHub 与其他软件的账号关联
- [actions](docs/specs/actions.md)：确认后操作（草案）
- [assist](docs/specs/assist.md)：搜索、条目摘要与 AI 辅助

## 约定

个人配置、数据和凭据放在仓库之外。本工具不收集遥测数据。

## 许可证

[Apache-2.0](LICENSE)。未修改引入的第三方依赖及其许可说明见 [NOTICE](NOTICE)。
