"""Values shared by the verifier, business authorization and receipt provider."""

import re
from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Any, Protocol, Self
from uuid import UUID

from pydantic import AnyUrl, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.execution.errors import ExecutionState
from app.core.results.models import ResultMeta, ResultSource

OPERATION_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"


def freeze(value, *, projection=False):
    if isinstance(value, Mapping):
        key_types = (str,) if projection else (str, int)
        if any(type(k) not in key_types for k in value):
            raise ValueError("unsupported authorization key")
        return MappingProxyType({k: freeze(v, projection=projection) for k, v in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(freeze(v, projection=projection) for v in value)
    if value is None or type(value) in (str, int, float, bool):
        return value
    if not projection:
        if isinstance(value, AnyUrl):
            return str(value)
        if isinstance(value, bytes):
            return bytes(value)
        if isinstance(value, BaseModel):
            fields = {k: getattr(value, k) for k in type(value).model_fields}
            extra = value.model_extra or {}
            if fields.keys() & extra.keys():
                raise ValueError("ambiguous authorization fields")
            return freeze(fields | extra)
        if isinstance(value, (datetime, date, time, Decimal, UUID, Enum)):
            return value
        if isinstance(value, (set, frozenset)):
            return frozenset(map(freeze, value))
    raise ValueError("unsupported authorization value")


class SubjectKind(str, Enum):
    USER = "user"
    SERVICE = "service"


def nonblank(value):
    return type(value) is str and bool(value.strip())


@dataclass(frozen=True, slots=True)
class Principal:
    subject_kind: SubjectKind
    subject_id: str
    application_id: str
    scopes: frozenset[str]

    def __post_init__(self):
        if not isinstance(self.subject_kind, SubjectKind) or not all(
            map(nonblank, (self.subject_id, self.application_id))
        ):
            raise ValueError("invalid identity")
        if not isinstance(self.scopes, (set, frozenset)) or not all(map(nonblank, self.scopes)):
            raise ValueError("invalid scopes")
        object.__setattr__(self, "scopes", frozenset(self.scopes))


@dataclass(frozen=True, slots=True)
class AccessContext:
    principal: Principal
    tool_name: str
    arguments: Mapping[str, Any]
    request_id: str
    operation_id: str | None = None
    args_digest: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "arguments", freeze(self.arguments))


@dataclass(frozen=True, slots=True)
class AccessDecision:
    allowed: bool
    business_code: str | None = None
    result_scope: Mapping[str, object] | None = None

    def __post_init__(self):
        if type(self.allowed) is not bool:
            raise ValueError("expected boolean decision")
        if self.business_code is not None and not re.fullmatch(
            "[A-Z][A-Z0-9_]{1,63}", self.business_code
        ):
            raise ValueError("invalid business code")
        if self.result_scope is not None:
            if not isinstance(self.result_scope, Mapping):
                raise ValueError("invalid projection")
            object.__setattr__(self, "result_scope", freeze(self.result_scope, projection=True))


class OperationConflictError(Exception):
    def __init__(self):
        super().__init__()


class OperationReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    operation_id: str = Field(pattern=OPERATION_ID)
    execution_state: ExecutionState
    recorded_at: datetime
    public_message: str | None = None
    business_reference: str | None = None

    @field_validator("recorded_at")
    @classmethod
    def aware(cls, value):
        if value.utcoffset() is None:
            raise ValueError("recorded_at requires a timezone")
        return value


class OperationReceiptResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    result_meta: ResultMeta
    found: bool
    receipt: OperationReceipt | None

    @model_validator(mode="after")
    def check_presence(self) -> Self:
        if self.found != (self.receipt is not None):
            raise ValueError("receipt presence mismatch")
        return self


class DelegationVerifier(Protocol):
    def verify(self, token: str) -> Principal | Awaitable[Principal]: ...


class AuthorizationPolicy(Protocol):
    def authorize(self, context: AccessContext) -> AccessDecision | Awaitable[AccessDecision]: ...


class ReceiptProvider(AuthorizationPolicy, Protocol):
    source: ResultSource

    async def lookup(
        self, operation_id: str, *, principal: Principal
    ) -> OperationReceipt | None: ...
