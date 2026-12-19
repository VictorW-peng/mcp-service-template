"""Public output narrowing and static public-model validation.

This module only sees public models and trusted call context. It never receives raw
requests, credentials or resource handles.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
import inspect
from types import MappingProxyType, UnionType
from typing import Annotated, Any, Literal, Union, get_args, get_origin, get_type_hints
from uuid import UUID

from jsonschema import Draft202012Validator
from pydantic import BaseModel

from app.core.results.models import ResultMeta

_SCALAR_TYPES = (str, int, float, bool, datetime, date, time, UUID, Decimal)


@dataclass(frozen=True, slots=True)
class OutputContext:
    """Only the trusted facts an output policy is allowed to see."""

    tool_name: str
    request_id: str
    scope: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.tool_name, str) or not self.tool_name:
            raise ValueError("tool_name must be a non-empty string")
        if not isinstance(self.request_id, str) or not self.request_id:
            raise ValueError("request_id must be a non-empty string")
        if self.scope is not None:
            if not isinstance(self.scope, Mapping):
                raise ValueError("scope must be a read-only mapping or None")
            object.__setattr__(self, "scope", MappingProxyType(dict(self.scope)))


class OutputPolicy(ABC):
    """A synchronous policy that may only narrow one already-public result."""

    @abstractmethod
    def apply(self, result: BaseModel, context: OutputContext) -> BaseModel:
        """Return an equally-typed, narrower public result."""


def return_model_for(fn: Any) -> type[BaseModel]:
    """Return the declared named Pydantic result model or reject the registration."""
    try:
        hints = get_type_hints(fn, include_extras=True)
        annotation = hints.get("return", inspect.signature(fn).return_annotation)
    except Exception:
        annotation = getattr(fn, "__annotations__", {}).get("return")
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    if not (isinstance(annotation, type) and issubclass(annotation, BaseModel)):
        raise ValueError("result-enabled tool must declare a named Pydantic return model")
    if annotation is BaseModel:
        raise ValueError("result-enabled tool must declare a concrete named return model")
    return annotation


def _scalar_literal(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _check_annotation(annotation: Any, path: str, seen: set[type]) -> None:
    if annotation is None or annotation is type(None):
        return
    if isinstance(annotation, type):
        if issubclass(annotation, BaseModel):
            _check_model(annotation, path, seen)
            return
        if issubclass(annotation, Enum):
            return
        if annotation in _SCALAR_TYPES:
            return
        raise ValueError(f"uncontrolled public field type at {path}: {annotation!r}")
    origin = get_origin(annotation)
    if origin is Annotated:
        _check_annotation(get_args(annotation)[0], path, seen)
        return
    if origin in (Union, UnionType):
        for arg in get_args(annotation):
            _check_annotation(arg, path, seen)
        return
    if origin is Literal:
        for arg in get_args(annotation):
            if not _scalar_literal(arg):
                raise ValueError(f"uncontrolled literal at {path}")
        return
    if origin in (list, set, frozenset, tuple):
        for arg in get_args(annotation):
            if arg is Ellipsis:
                continue
            _check_annotation(arg, path + "[]", seen)
        return
    if origin is dict:
        raise ValueError(f"uncontrolled dict public field at {path}")
    raise ValueError(f"uncontrolled public field type at {path}: {annotation!r}")


def _check_model(model: type[BaseModel], path: str, seen: set[type]) -> None:
    if model in seen:
        return
    seen.add(model)
    if (model.model_config or {}).get("extra") != "forbid":
        raise ValueError(f"public model {path} must set extra='forbid'")
    for name, field in model.model_fields.items():
        _check_annotation(field.annotation, f"{path}.{name}", seen)


def validate_public_model(model: type[BaseModel]) -> None:
    """Reject open models, arbitrary containers and untyped public fields."""
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        raise ValueError("result-enabled tool must declare a named Pydantic return model")
    _check_model(model, model.__name__, set())
    meta_field = model.model_fields.get("result_meta")
    if meta_field is None or meta_field.annotation is not ResultMeta:
        raise ValueError(
            "result-enabled public model must declare result_meta: ResultMeta at top level"
        )


def validated_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Return a checked JSON Schema for the declared public output model."""
    schema = model.model_json_schema()
    Draft202012Validator.check_schema(schema)
    return schema


def check_timezone_aware_times(value: Any, annotation: Any, path: str = "") -> None:
    """Reject naive datetimes anywhere in a public output model (ISO 8601 needs tz)."""
    if value is None:
        return
    if annotation is datetime or (
        isinstance(annotation, type) and issubclass(annotation, datetime)
    ):
        if isinstance(value, datetime) and value.utcoffset() is None:
            raise ValueError(f"public datetime without timezone at {path or 'result'}")
        return
    origin = get_origin(annotation)
    if origin is Annotated:
        check_timezone_aware_times(value, get_args(annotation)[0], path)
        return
    if origin in (Union, UnionType):
        for arg in get_args(annotation):
            check_timezone_aware_times(value, arg, path)
        return
    if origin in (list, set, frozenset, tuple):
        args = get_args(annotation)
        item_annotation = args[0] if args and args[0] is not Ellipsis else Any
        for index, item in enumerate(value):
            check_timezone_aware_times(item, item_annotation, f"{path}[{index}]")
        return
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        for name, field in annotation.model_fields.items():
            check_timezone_aware_times(
                getattr(value, name, None), field.annotation, f"{path}.{name}"
            )
