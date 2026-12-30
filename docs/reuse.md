# 开源复用

原则：能当依赖用的库直接依赖；许可为 MIT、BSD、Apache-2.0 或同类宽松许可的代码，改写进本仓库并保留出处；许可证不兼容、会另存 GitHub 令牌、或与本机 `gh` 身份冲突的项目，只看交互，不搬代码。新增依赖仍按 [AGENTS.md](../AGENTS.md) 先确认。

本页对应决策见 [decisions](decisions.md)。工期按 [roadmap](roadmap.md) 的 77.5 人日估算。

## 整仓产品

这些工具可以在旁边用，不作为本仓库的底座或依赖。

| 项目 | 许可 | 可参考的产品行为 | 不采用的原因 |
|---|---|---|---|
| [Octobox](https://github.com/octobox/octobox) | AGPL-3.0 | 归档后再出现、键盘操作 | 代码不能并入 Apache-2.0；要 OAuth 并保存令牌；只覆盖通知，覆盖不了按路径发现的待检视 PR |
| [Gitify](https://github.com/gitify-app/gitify) | MIT | 通知轮询和详情补全，见下文「可借鉴代码」 | Electron 桌面通知栏，没有本产品的状态判断 |
| [gh-dash](https://github.com/dlvhdr/gh-dash) | MIT | 列表轻量字段、详情再补全 | Go 写的终端界面，没有本地检视进度和收件箱分组 |
| [Datasette](https://datasette.io/) | Apache-2.0 | SQLite 只读浏览 | 面向任意 SQL；[views](specs/views.md) 禁止用户写 SQL |
| GitHub [Scheduled reminders](https://docs.github.com/en/subscriptions-and-notifications/concepts/scheduled-reminders) | 平台功能 | 给已被请求评审的人发 Slack | 有仓库数和条数上限，覆盖不了「改到我的路径却没人叫我」 |

Gitify 会读取 `gh` 里的令牌再自己调 API。本仓库只通过 `gh api` 访问 GitHub，不取出、不保存令牌。

## 直接当依赖

| 库 | 许可 | 用在 | 何时引入 |
|---|---|---|---|
| FastAPI、Jinja2、[`uvicorn`](https://www.uvicorn.org/) | MIT / BSD | 已定的网页层；`uvicorn` 负责本机监听 | F1 |
| [`httpx`](https://www.python-httpx.org/) | BSD | 仅测试：FastAPI / Starlette 测试客户端 | F1 |
| [`python-multipart`](https://github.com/Kludex/python-multipart) | Apache-2.0 | 页面表单提交 | F1 |
| Ruff、mypy、pytest、import-linter、uv | 各自宽松许可 | 已定的检查与打包 | F1 |
| [`codeowners`](https://github.com/sbdchd/codeowners) | MIT | 解析 CODEOWNERS；`of()` 已按最后一条匹配规则取所有者 | A1、B6 |
| [`pathspec`](https://github.com/cpburnz/python-pathspec) | MPL-2.0 | 用户配置的路径 glob；作为未修改的依赖引入，并保留其许可说明 | F3、B6 |
| [`filelock`](https://github.com/tox-dev/py-filelock) | MIT | 单数据目录只允许一个后台实例 | F7 |
| [`platformdirs`](https://github.com/platformdirs/platformdirs) | MIT | 配置目录和数据目录 | F5 |
| [`keyring`](https://github.com/jaraco/keyring) | MIT | 模型密钥、Slack 令牌进系统钥匙串 | C16、E6 |
| [`slack-sdk`](https://github.com/slackapi/python-slack-sdk) | MIT | Slack 发送和成员搜索 | E10 |
| [`detect-secrets`](https://github.com/Yelp/detect-secrets) | Apache-2.0 | 密钥扫描；内网地址规则另补 | E2 |

命令行用标准库 `argparse`。配置用标准库 `tomllib`。SQLite 迁移用标准库实现，按编号记录已应用项并支持非连续编号，不另引第三方迁移库。
`pathspec` 做 glob；CODEOWNERS 用 `codeowners`，因为 GitHub 的 CODEOWNERS 不支持 `!` 否定和 `[ ]` 字符组，且最后一条匹配生效。

不引入：`PyGithub`（LGPL，且只覆盖 REST）、`githubkit`（要在本进程持有令牌）、`fastapi[standard]`（会带入未批准的额外依赖）、各类 Slack 提醒 Action（跑在仓库 CI 上）。

## 可借鉴代码

借鉴指阅读后按本仓库的分层和领域对象改写，不整文件搬进仓库。合入时在对应源文件注明来源仓库、路径和许可证。

| 来源 | 许可 | 借鉴什么 | 落到哪 | 改写时要守住 |
|---|---|---|---|---|
| [`cli/cli` 的 `api/query_builder.go`](https://github.com/cli/cli/blob/trunk/api/query_builder.go) | MIT | PR/Issue 的 GraphQL 字段片段：评审、评审请求（含 User/Bot/Team）、文件、`statusCheckRollup`、关闭关联 Issue、评论分页 | A1、A2、C2 的查询文本 | 只取规格需要的字段；继续走 `gh api graphql` |
| [`gh-dash` 的 `internal/data/prapi.go`](https://github.com/dlvhdr/gh-dash/blob/main/internal/data/prapi.go) | MIT | 两阶段拉取：搜索列表用轻量字段，单条详情再取评审线程、检查和文件；`reviewThreads.isResolved`；待批准的 check suite 可能还不在 `statusCheckRollup` 里 | A1、A2、B3 | 发现阶段与补全阶段分开，符合 [sync](specs/sync.md) |
| Gitify 的 [`pull.graphql`](https://github.com/gitify-app/gitify/blob/main/src/renderer/utils/forges/github/graphql/pull.graphql)、[`issue.graphql`](https://github.com/gitify-app/gitify/blob/main/src/renderer/utils/forges/github/graphql/issue.graphql)、[`enrich.ts`](https://github.com/gitify-app/gitify/blob/main/src/renderer/utils/forges/github/enrich.ts)、[`MergeQueryBuilder.ts`](https://github.com/gitify-app/gitify/blob/main/src/renderer/utils/forges/github/graphql/MergeQueryBuilder.ts) | MIT | 通知列表只作补充信号；用 GraphQL 别名按批补全 Issue/PR；一批 50 条，失败则拆半，再退回单条 | C2 | 「涉及我的」仍以搜索为主；通知接口只提供额外线索 |
| [GitHub 通知接口说明](https://docs.github.com/en/rest/activity/notifications) | 文档 | `X-Poll-Interval`；条件请求优先带 `If-None-Match`/`ETag`。文档仍写 `If-Modified-Since`，实现前用真实响应核对是否返回 304 | C2 | 通知接口不能替代搜索和对账 |
| GitHub [CODEOWNERS 语法](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners) | 文档 | 最后一条匹配生效、路径大小写敏感、非法行跳过 | B6 | 解析交给 `codeowners` 库 |
| Octobox 的归档与再出现 | 只借交互 | 无活动则离开首页，有新动静再回来 | C5、C6 | 不复制其 Ruby 源码 |

`cli/cli` 的检查汇总查询已处理 `CheckRun` 与 `StatusContext` 两种节点，以及 `pageInfo` 续页。写 A11 时先对照这些片段，再按本仓库字段裁剪。

## 必须自写

这些是产品本身，现成工具没有同等规则：

- 我的 PR 卡在哪、轮到谁（[my-prs](specs/my-prs.md)）
- 按路径发现待检视 PR，以及检视进度（[review-queue](specs/review-queue.md)）
- 收件箱分组、相关性、为何出现（[inbox](specs/inbox.md)）
- 按条目绑定并恢复本机会话（[sessions](specs/sessions.md)）
- 诊断页
- 社区分诊队列
- 确认后才写到 GitHub
- 配置合并和私有仓库备份

领域规则、同步编排、页面和本地跟踪仍按任务表实现。复用只缩短平台接入和基础设施。

## 工作量

| 范围 | 现估算 | 复用后大约 | 省下 |
|---|---|---|---|
| 准备与个人核心 M0–M3 | 48 人日 | 42–44 | 3–5 |
| 分发与社区 M4–M7 | 29.5 人日 | 24–26 | 4–6 |
| 全部 | 77.5 人日 | 66–70 | 7–11 |

省下的主要来自：

- 依赖：锁、目录、CODEOWNERS、钥匙串、Slack、密钥扫描，大约 3–5 人日
- 借鉴：GraphQL 字段、两阶段拉取、通知分批补全、检查节点处理，大约 3–5 人日
- 交互：归档后再出现、列表与详情分离，大约 1–2 人日

A4、B5、C3、C5、同步和页面仍是大头。套用 Octobox 或 Datasette 后还要改登录方式、许可证和产品规则，总工作量通常不会下降。M1 结束后按实际耗时校准。

## 引入顺序

1. F1：网页、`uvicorn`、表单解析、测试用 `httpx` 与检查工具。
2. F3、F5、F7：`pathspec`、`platformdirs`、`filelock`。
3. A1、A11、B6：`codeowners`；按上表改写 GraphQL 片段。
4. C2、C16：通知轮询和分批补全；`keyring`（GitHub Models 可选只读令牌）。
5. M6：`slack-sdk`、`detect-secrets`。
