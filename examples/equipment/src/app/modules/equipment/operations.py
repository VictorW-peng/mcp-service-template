"""Local-only permission table, alarm acknowledgement and owned receipts."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

from app.extensions import (
    AccessDecision,
    ExecutionState,
    OperationConflictError,
    OperationReceipt,
    SubjectKind,
    build_result_meta,
    current_access_context,
    record_write_dispatch,
    record_write_outcome,
)
from .errors import scope_denied
from .mock.data import ALARMS
from .schemas import AcknowledgeAlarmResult
from .service import MOCK_RESULT_SOURCE, ALLOWED_DEVICES


@dataclass(frozen=True)
class Entry:
    fingerprint: tuple[str, str]
    receipt: OperationReceipt


def owner(principal):
    return principal.application_id, principal.subject_kind, principal.subject_id


class Operations:
    """One source on the application's event loop. No await during compare-and-register."""

    def __init__(self):
        self.grants = {
            ("agent", SubjectKind.USER, "u1"): set(ALLOWED_DEVICES),
            ("agent", SubjectKind.USER, "u2"): {("W01", "B09")},
            ("backup", SubjectKind.USER, "u1"): {("W01", "B09")},
            ("agent", SubjectKind.SERVICE, "u1"): {("W01", "B09")},
        }
        self.actions = {
            identity: {"status", "alarms", "get_operation_receipt"} for identity in self.grants
        }
        self.actions["agent", SubjectKind.USER, "u1"].add("acknowledge_alarm")
        self.records = {}
        self.acknowledged = set()
        self.effects = 0
        self.lose_response = False
        self.pending = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()

    def start(self):
        pass

    def close(self):
        self.resume.set()

    def allowed(self, context):
        identity = owner(context.principal)
        devices = self.grants.get(identity)
        if (
            not devices
            or context.tool_name not in self.actions.get(identity, ())
            or "equipment." + context.tool_name not in context.principal.scopes
        ):
            return False
        if context.tool_name == "get_operation_receipt":
            return True
        args = context.arguments
        device = (args["workshop_id"], args["device_id"])
        if device not in devices:
            return False
        if context.tool_name == "acknowledge_alarm":
            return (
                sum(
                    (row["workshop_id"], row["device_id"]) == device
                    and row["alarm_ref"] == args["alarm_ref"]
                    for row in ALARMS
                )
                == 1
            )
        return True

    def require_access(self):
        if not self.allowed(current_access_context()):
            raise scope_denied()

    async def acknowledge(self, context):
        self.require_access()
        key = (*owner(context.principal), context.operation_id)
        fingerprint = (context.tool_name, context.args_digest)
        prior = self.records.get(key)
        if prior:
            if prior.fingerprint != fingerprint:
                raise OperationConflictError()
            if prior.receipt.execution_state is ExecutionState.UNKNOWN:
                raise TimeoutError
            record_write_outcome(prior.receipt.execution_state)
            if prior.receipt.execution_state is ExecutionState.REJECTED:
                raise scope_denied()
            return prior.receipt.business_reference

        def save(state, reference=None):
            self.records[key] = Entry(
                fingerprint,
                OperationReceipt(
                    operation_id=context.operation_id,
                    execution_state=state,
                    recorded_at=datetime.now(UTC),
                    business_reference=reference,
                ),
            )

        save(ExecutionState.UNKNOWN)
        record_write_dispatch()
        self.resume_loop = asyncio.get_running_loop()
        self.pending.set()
        await self.resume.wait()
        if not self.allowed(context):
            save(ExecutionState.REJECTED)
            record_write_outcome(ExecutionState.REJECTED)
            raise scope_denied()
        ref = context.arguments["alarm_ref"]
        if ref not in self.acknowledged:
            self.acknowledged.add(ref)
            self.effects += 1
        save(ExecutionState.COMPLETED, ref)
        if self.lose_response:
            self.lose_response = False
            raise TimeoutError
        record_write_outcome(ExecutionState.COMPLETED)
        return ref


class EquipmentAccess:
    source = MOCK_RESULT_SOURCE

    def __init__(self, context):
        self.operations = context.resources.provider("equipment.operations")

    def authorize(self, context):
        public = context.principal.subject_kind is SubjectKind.SERVICE
        return AccessDecision(
            self.operations().allowed(context), result_scope={"public_only": public}
        )

    async def lookup(self, operation_id, *, principal):
        source = self.operations()
        source.require_access()
        entry = source.records.get((*owner(principal), operation_id))
        return entry.receipt if entry else None

    async def acknowledge(self):
        source = self.operations()
        source.require_access()
        ref = await source.acknowledge(current_access_context())
        return AcknowledgeAlarmResult(
            alarm_ref=ref,
            acknowledged=True,
            result_meta=build_result_meta(sources=[self.source], data_time=None),
        )
