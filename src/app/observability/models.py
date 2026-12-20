"""Only bounded, immutable scalar events cross the audit queue."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
Reference = Annotated[str, Field(pattern=r"^hmac-sha256:[a-f0-9]{64}$")]
Check = Literal["not_required", "not_evaluated", "passed", "denied", "error"]
Execution = Literal["not_sent", "completed", "rejected", "unknown"]
Stage = Literal[
    "tool_lookup",
    "authentication",
    "input_validation",
    "authorization",
    "confirmation",
    "operation_validation",
    "execution",
    "dependency",
    "output_processing",
    "protocol",
]


@dataclass(frozen=True, slots=True)
class ToolCallContext:
    request_id: str
    run_id: str | None
    invocation_id: str | None


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_max_length=256, allow_inf_nan=False)
    event_version: Literal[1] = 1
    timestamp: str = Field(
        default_factory=lambda: datetime.now(UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
    service_name: str
    service_version: str
    environment: Literal["local", "test", "production"]
    http_request_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{1,128}$")] | None


class TransportRejected(Event):
    event_type: Literal["transport.rejected"] = "transport.rejected"
    reason: Literal["bearer", "host", "origin", "other"]
    response_status: int


class InvalidCorrelation(Event):
    event_type: Literal["correlation.invalid"] = "correlation.invalid"
    field: Literal["run_id", "invocation_id", "http_request_id"]
    request_id: Identifier | None


class ToolEvent(Event):
    module_name: str
    tool_name: str
    read_only: bool | None
    request_id: Identifier
    run_id: Identifier | None
    invocation_id: Identifier | None


class ToolStarted(ToolEvent):
    event_type: Literal["tool.started"] = "tool.started"


class ToolAuditEvent(ToolEvent):
    event_type: Literal["tool.finished"] = "tool.finished"
    subject_kind: Literal["user", "service"] | None = None
    subject_ref: Reference | None = None
    operation_ref: Reference | None = None
    application_id: Identifier | None = None
    audit_key_id: Identifier | None = None
    authentication_status: Check = "not_required"
    authorization_status: Check = "not_required"
    confirmation_status: Check = "not_required"
    receipt_found: bool | None = None
    receipt_execution_state: Execution | None = None
    status: Literal["success", "rejected", "failed", "timeout", "unknown", "cancelled"]
    execution_state: Execution | None
    duration_ms: float = Field(ge=0)
    error_code: str | None
    failure_stage: Stage | None
    output_bytes: int | None = None
    item_count: int | None = None
    truncated: bool | None = None
    truncation_reason: Literal["row_limit", "size_limit", "pagination"] | None = None


AuditEvent = ToolStarted | ToolAuditEvent | TransportRejected | InvalidCorrelation
