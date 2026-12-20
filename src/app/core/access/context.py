import logging
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal

from app.core import request_context
from app.core.execution.errors import ExecutionState
from app.core.execution.evidence import WriteEvidence

from .models import AccessContext, Principal

AccessStatus = Literal["not_required", "not_evaluated", "passed", "denied", "error"]

active_access: ContextVar[AccessContext | None] = ContextVar("active_access", default=None)


def current_access_context() -> AccessContext:
    context = active_access.get()
    if context is None or access_call.get().closed:
        raise RuntimeError("no active access context")
    return context


@dataclass(frozen=True, slots=True)
class AccessFacts:
    request_id: str
    authentication_status: AccessStatus
    authorization_status: AccessStatus
    confirmation_status: AccessStatus
    subject_kind: str | None
    application_id: str | None
    receipt_found: bool | None
    receipt_execution_state: ExecutionState | None
    execution_state: ExecutionState
    failure_stage: str | None
    code: str | None
    subject_ref: str | None
    operation_ref: str | None
    audit_key_id: str | None

    def audit_fields(self):
        return dict(
            authentication_status=self.authentication_status,
            authorization_status=self.authorization_status,
            confirmation_status=self.confirmation_status,
            subject_kind=self.subject_kind,
            subject_ref=self.subject_ref,
            application_id=self.application_id,
            operation_ref=self.operation_ref,
            audit_key_id=self.audit_key_id,
            receipt_found=self.receipt_found,
            receipt_execution_state=self.receipt_execution_state,
        )


@dataclass(slots=True)
class AccessCall:
    request_id: str
    closed: bool = False
    authentication: AccessStatus = "not_evaluated"
    authorization: AccessStatus = "not_evaluated"
    confirmation: AccessStatus = "not_required"
    principal: Principal | None = None
    digest: str | None = None
    evidence: WriteEvidence | None = None
    receipt_found: bool | None = None
    receipt_state: ExecutionState | None = None
    stage: str = "authentication"
    state: ExecutionState = ExecutionState.NOT_SENT
    code: str | None = None
    operation: str | None = None

    def snapshot(self, key):
        p = self.principal
        application = subject_ref = operation_ref = key_id = None
        if p and self.authentication == "passed":
            try:
                application, subject_ref, operation_ref, key_id = key.references(
                    p.application_id, p.subject_kind.value, p.subject_id, self.operation
                )
            except Exception:
                logging.getLogger("app.security").warning("audit_redaction_failed")
        return AccessFacts(
            self.request_id,
            self.authentication,
            self.authorization,
            self.confirmation,
            p.subject_kind.value if p else None,
            application,
            self.receipt_found,
            self.receipt_state,
            self.state,
            self.stage or None,
            self.code,
            subject_ref,
            operation_ref,
            key_id,
        )


access_call: ContextVar[AccessCall] = ContextVar("access_call")


@contextmanager
def isolated_call(call):
    token = access_call.set(call)
    active = active_access.set(None)
    scope = request_context.result_scope.set(None)
    write = request_context.write_evidence.set(None)
    try:
        yield
    finally:
        call.closed = True
        request_context.write_evidence.reset(write)
        request_context.result_scope.reset(scope)
        active_access.reset(active)
        access_call.reset(token)
