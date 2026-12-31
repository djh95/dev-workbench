"""本机 TOML 配置加载。未知键拒绝，缺省文件使用默认值。"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from dev_workbench.infra.paths import config_file, ensure_private_dir

# 本机 TOML 键、类型和默认值。
# repositories: list[{full_name: str, paths: list[str] = [], local_dir: str = "",
#                     agent_entry: str = "", allow_external_model: bool = False}]，默认 []
# keywords.enabled: bool，默认 False
# keywords.items: list[str]，默认 []
# backup.enabled: bool，默认 False
# agents.default_entry: str，默认 ""

_TOP_LEVEL_KEYS = frozenset({"repositories", "keywords", "backup", "agents"})
_REPOSITORY_KEYS = frozenset(
    {"full_name", "paths", "local_dir", "agent_entry", "allow_external_model"}
)
_KEYWORDS_KEYS = frozenset({"enabled", "items"})
_BACKUP_KEYS = frozenset({"enabled"})
_AGENTS_KEYS = frozenset({"default_entry"})


class ConfigError(Exception):
    """本机配置无法使用。"""


@dataclass(frozen=True)
class RepositoryScope:
    """一个已确认仓库及其关注路径、本机目录和入口覆盖。"""

    full_name: str
    paths: tuple[str, ...]
    local_dir: str = ""
    agent_entry: str = ""
    allow_external_model: bool = False


@dataclass(frozen=True)
class LocalConfig:
    """本机个人配置。"""

    repositories: tuple[RepositoryScope, ...]
    keywords_enabled: bool
    keywords: tuple[str, ...]
    backup_enabled: bool
    default_entry: str


def default_config() -> LocalConfig:
    """返回缺省本机配置。"""
    return LocalConfig(
        repositories=(),
        keywords_enabled=False,
        keywords=(),
        backup_enabled=False,
        default_entry="",
    )


def load_local_config(path: Path | None = None) -> LocalConfig:
    """读取本机 TOML。文件不存在时返回默认值。"""
    target = config_file() if path is None else path
    if not target.exists():
        return default_config()
    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as err:
        raise ConfigError(f"config file is not valid TOML: {target}") from err
    except OSError as err:
        raise ConfigError(f"config file cannot be read: {target}") from err
    return parse_local_config(raw)


def parse_local_config(raw: Mapping[str, object]) -> LocalConfig:
    """校验并构造本机配置。"""
    _reject_unknown(raw, _TOP_LEVEL_KEYS, "top-level")
    repositories = _parse_repositories(raw.get("repositories", []))
    keywords_table = _as_table(raw.get("keywords", {}), "keywords")
    _reject_unknown(keywords_table, _KEYWORDS_KEYS, "keywords")
    backup_table = _as_table(raw.get("backup", {}), "backup")
    _reject_unknown(backup_table, _BACKUP_KEYS, "backup")
    agents_table = _as_table(raw.get("agents", {}), "agents")
    _reject_unknown(agents_table, _AGENTS_KEYS, "agents")
    return LocalConfig(
        repositories=repositories,
        keywords_enabled=_as_bool(keywords_table.get("enabled", False), "keywords.enabled"),
        keywords=_as_str_tuple(keywords_table.get("items", []), "keywords.items"),
        backup_enabled=_as_bool(backup_table.get("enabled", False), "backup.enabled"),
        default_entry=_as_optional_str(
            agents_table.get("default_entry", ""), "agents.default_entry"
        ),
    )


def prepare_config_dir() -> Path:
    """确保配置目录存在。"""
    return ensure_private_dir(config_file().parent)


def _parse_repositories(value: object) -> tuple[RepositoryScope, ...]:
    if not isinstance(value, list):
        raise ConfigError("repositories must be an array of tables")
    parsed: list[RepositoryScope] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        table = _as_table(item, f"repositories[{index}]")
        _reject_unknown(table, _REPOSITORY_KEYS, f"repositories[{index}]")
        full_name = _as_str(table.get("full_name"), f"repositories[{index}].full_name")
        if "/" not in full_name or full_name.startswith("/") or full_name.endswith("/"):
            raise ConfigError(f"repositories[{index}].full_name must be owner/name")
        if full_name in seen:
            raise ConfigError(f"duplicate repository: {full_name}")
        seen.add(full_name)
        paths = _as_str_tuple(table.get("paths", []), f"repositories[{index}].paths")
        parsed.append(
            RepositoryScope(
                full_name=full_name,
                paths=paths,
                local_dir=_as_optional_str(
                    table.get("local_dir", ""), f"repositories[{index}].local_dir"
                ),
                agent_entry=_as_optional_str(
                    table.get("agent_entry", ""), f"repositories[{index}].agent_entry"
                ),
                allow_external_model=_as_bool(
                    table.get("allow_external_model", False),
                    f"repositories[{index}].allow_external_model",
                ),
            )
        )
    return tuple(parsed)


def _reject_unknown(table: Mapping[str, object], allowed: frozenset[str], label: str) -> None:
    unknown = sorted(key for key in table if key not in allowed)
    if unknown:
        listed = ", ".join(unknown)
        raise ConfigError(f"unknown key in {label}: {listed}")


def _as_table(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise ConfigError(f"{label} must be a table")
    return MappingProxyType(value)


def _as_bool(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{label} must be a boolean")
    return value


def _as_str(value: object, label: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise ConfigError(f"{label} must be a non-empty string")
    return value


def _as_optional_str(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{label} must be a string")
    return value


def _as_str_tuple(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise ConfigError(f"{label} must be an array of strings")
    items: list[str] = []
    for index, item in enumerate(value):
        items.append(_as_str(item, f"{label}[{index}]"))
    return tuple(items)
