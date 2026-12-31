"""把分块数据写成 JSON，供 SQLite 仓储读写。"""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import get_args, get_origin, get_type_hints

from dev_workbench.domain.shared.enums import UNKNOWN, Unknown
from dev_workbench.domain.shared.errors import InvalidInputError
from dev_workbench.domain.shared.parts import (
    Activities,
    Checks,
    Files,
    Links,
    PartData,
    Reviews,
    Summary,
)
from dev_workbench.domain.shared.values import CommitSha

_PART_TYPES: dict[str, type[PartData]] = {
    "summary": Summary,
    "files": Files,
    "checks": Checks,
    "reviews": Reviews,
    "activities": Activities,
    "links": Links,
}


def dump_part(data: PartData) -> str:
    return json.dumps(_encode(data), separators=(",", ":"), ensure_ascii=True)


def load_part(kind: str, payload: str) -> PartData:
    cls = _PART_TYPES.get(kind)
    if cls is None:
        raise InvalidInputError(f"unknown part: {kind}")
    loaded = _decode(cls, json.loads(payload))
    if not isinstance(loaded, cls):
        raise InvalidInputError(f"{kind} payload has the wrong type")
    return loaded


def _encode(value: object) -> object:
    if value is UNKNOWN:
        return "unknown"
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, CommitSha):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _encode(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, tuple):
        return [_encode(item) for item in value]
    return value


def _decode(cls: object, value: object) -> object:
    if cls is datetime:
        return _decode_time(value)
    if cls is CommitSha:
        return _decode_sha(value)
    if isinstance(cls, type) and issubclass(cls, Enum):
        return UNKNOWN if value == "unknown" and cls is not Unknown else cls(value)
    origin = get_origin(cls)
    if origin is tuple:
        return _decode_tuple(cls, value)
    if origin is not None:
        return _decode_union(cls, value)
    if isinstance(cls, type) and is_dataclass(cls):
        return _decode_dataclass(cls, value)
    return value


def _decode_time(value: object) -> datetime:
    if not isinstance(value, str):
        raise InvalidInputError("datetime must be text")
    return datetime.fromisoformat(value)


def _decode_sha(value: object) -> CommitSha:
    if not isinstance(value, str):
        raise InvalidInputError("commit sha must be text")
    return CommitSha(value)


def _decode_tuple(cls: object, value: object) -> tuple[object, ...]:
    args = get_args(cls)
    item_type = args[0] if args else object
    if not isinstance(value, list):
        raise InvalidInputError("tuple field must be a list")
    return tuple(_decode(item_type, item) for item in value)


def _decode_union(cls: object, value: object) -> object:
    args = [arg for arg in get_args(cls) if arg is not type(None)]
    if value is None:
        return None
    if len(args) == 1:
        return _decode(args[0], value)
    if Unknown in args and value == "unknown":
        return UNKNOWN
    for arg in args:
        if arg is bool and isinstance(value, bool):
            return value
        if isinstance(arg, type) and issubclass(arg, Enum) and isinstance(value, str):
            return arg(value)
    raise InvalidInputError("union field has an unsupported value")


def _decode_dataclass(cls: type[object], value: object) -> object:
    if not isinstance(value, dict):
        raise InvalidInputError("object field must be a mapping")
    hints = get_type_hints(cls)
    kwargs = {name: _decode(hints[name], value.get(name)) for name in hints}
    return cls(**kwargs)
