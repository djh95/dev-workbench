# 代码风格

设计原则见 [AGENTS.md](../AGENTS.md) 和 [domain](domain.md)。本页只规定写法。能自动检查的规则由 F1 配进工具，工具结果优先。运行时依赖和可改写的开源代码见 [reuse](reuse.md)。

## 工具

| 用途 | 工具与设置 |
|---|---|
| 格式与静态检查 | Ruff，行宽 100 |
| 类型检查 | mypy，`--strict` |
| 测试 | pytest |
| 分层检查 | import-linter |
| 依赖与命令 | uv，配置集中在 `pyproject.toml` |

Ruff 至少启用 `E`、`F`、`W`、`I`、`N`、`UP`、`B`、`SIM`、`C4`、`DTZ`、`S`、`BLE`、`C90`。
测试代码允许使用 `assert`。忽略单条告警时写明规则编号和原因，不整体关闭。

## 命名

- 代码标识符用英文。模块、函数、变量用 `snake_case`，类用 `PascalCase`，常量用 `UPPER_CASE`，私有成员以 `_` 开头。
- 布尔值用 `is_`、`has_`、`can_` 开头。
- 带单位的数值在名字里写明，如 `timeout_seconds`；时长优先用 `timedelta`。
- 不用自造缩写。`pr`、`repo`、`ref`、`sha` 可以使用。
- 同一个概念全仓库只用一个词，以 [domain](domain.md) 为准。

## Python

- 所有函数和方法都写类型注解，使用 `X | None`、`list[str]` 等内置写法。
- 不用 `Any`。确需使用时限制在解析外部数据的边界内。
- 值对象和跨模块数据用 `@dataclass(frozen=True)`，固定取值用 `StrEnum`。
- 超过三个参数或有布尔开关的函数，用关键字参数调用。
- 先处理异常情况并提前返回，嵌套不超过三层。
- 函数尽量在 40 行以内，模块尽量在 400 行以内。超出时先考虑拆分。
- 有含义的数字和字符串提成常量。
- 时间一律用带时区的 UTC，由 `Clock` 提供。
- 只捕获能处理的具体异常。转换异常时用 `raise ... from err`。
- 日志用 `logging.getLogger(__name__)`，不用 `print`（命令行输出除外）。

## 注释与文档字符串

- 公开的接口、实体和策略写一句话文档字符串，说明用途和约定。
- 注释和文档字符串用中文，日志和内部异常信息用英文。
- `TODO` 必须附 Issue 号。不保留被注释掉的代码。

## 网页

- 模板只做展示，判断和格式化放在视图模型里。
- 用户可见文字全部来自文案表，键名形如 `review_queue.empty`。
- 使用语义化 HTML。状态不能只靠颜色区分，可交互元素能用键盘操作。
- CSS 类名用短横线连接，颜色和间距用公共变量。
- JavaScript 只做渐进增强，不引入构建步骤。

## SQL

- 关键字大写，表名和列名用 `snake_case`。
- 一律使用参数绑定。
- 时间存为 UTC 的 ISO 8601 文本。
- 已合并的迁移文件不再修改。

## 测试

- 测试目录对应源码目录，文件名 `test_<模块>.py`。
- 测试名描述行为，如 `test_stale_patch_does_not_overwrite`。
- 每个测试按准备、执行、断言组织。多组输入用 `pytest.mark.parametrize`。
- 优先用假实现，少用 mock。固定时间，不依赖真实等待。

## 提交

- 提交标题用 `<类型>: <简述>`，类型取 `feat`、`fix`、`refactor`、`style`、`test`、`docs`、`chore`。
- 格式化改动和逻辑改动分开提交。
