"""Authenticate raw requests, then authorize the SDK's final business values."""

import inspect
import re
from dataclasses import replace

from app.core import request_context
from app.core.execution.errors import ExecutionState
from app.core.execution.evidence import WriteEvidence
from app.core.results.errors import DEFAULT_MESSAGES, ToolFailure
from app.core.results.errors import PublicErrorCode as Code

from .context import AccessCall, active_access
from .credentials import Credentials, arguments_digest
from .models import (
    OPERATION_ID,
    AccessContext,
    AccessDecision,
    Principal,
    SubjectKind,
    nonblank,
)
from .policy import ToolAccessPolicy


def denied(code, business_code=None):
    return ToolFailure(code, DEFAULT_MESSAGES[code], ExecutionState.NOT_SENT, business_code)


class AccessControl:
    def __init__(self, settings, verifier, policies):
        if (
            verifier is None or any(p.confirmation_required for p in policies)
        ) and not settings.mcp_delegation_secret:
            raise ValueError("MCP_DELEGATION_SECRET")
        self.credentials = Credentials(settings)
        self.verifier = self.credentials if verifier is None else verifier
        if not callable(getattr(self.verifier, "verify", None)):
            raise ValueError("expected delegation verifier")

    async def authenticate(self, call: AccessCall, policy: ToolAccessPolicy, meta, arguments):
        if policy.confirmation_required:
            call.confirmation = "not_evaluated"
        try:
            token = meta.get("app/delegation")
            if not nonblank(token):
                raise ValueError
            result = self.verifier.verify(token)
            principal = await result if inspect.isawaitable(result) else result
            if type(principal) is not Principal:
                raise ValueError
            call.principal = replace(principal)
        except Exception:
            call.authentication = "denied"
            raise denied(Code.UNAUTHENTICATED) from None
        call.authentication = "passed"
        call.stage = "input_validation"
        if policy.operation_id_required:
            try:
                call.digest = arguments_digest(arguments)
            except Exception:
                raise denied(Code.INVALID_ARGUMENT) from None

    async def authorize(self, call: AccessCall, policy: ToolAccessPolicy, name, arguments, meta):
        call.stage = "authorization"
        principal = call.principal
        if principal is None:
            raise denied(Code.UNAUTHENTICATED)
        service = principal.subject_kind is SubjectKind.SERVICE
        if not principal.scopes.issuperset(policy.required_scopes) or (
            service and policy.operation_id_required
        ):
            call.authorization = "denied"
            raise denied(Code.ACCESS_DENIED)
        try:
            context = AccessContext(principal, name, arguments, call.request_id)
            decision = AccessDecision(True)
            if policy.authorize is not None:
                value = policy.authorize.authorize(context)
                decision = await value if inspect.isawaitable(value) else value
                if type(decision) is not AccessDecision:
                    raise ValueError
                decision = replace(decision)
        except Exception:
            call.authorization = "error"
            raise denied(Code.INTERNAL_ERROR) from None
        if not decision.allowed or (
            service and (decision.result_scope or {}).get("public_only") is not True
        ):
            call.authorization = "denied"
            raise denied(Code.ACCESS_DENIED, decision.business_code)
        call.authorization = "passed"
        if policy.operation_id_required:
            call.stage = "operation_validation"
            operation = meta.get("app/operation_id")
            if not isinstance(operation, str) or not re.fullmatch(OPERATION_ID, operation):
                raise denied(Code.INVALID_ARGUMENT)
            context = replace(context, operation_id=operation, args_digest=call.digest)
            call.operation = operation
            call.evidence = WriteEvidence()
        if policy.confirmation_required:
            call.stage = "confirmation"
            call.confirmation = "denied"
            if "app/confirmation" not in meta:
                raise denied(Code.CONFIRMATION_REQUIRED)
            try:
                self.credentials.consume(meta["app/confirmation"], context)
            except Exception:
                raise denied(Code.CONFIRMATION_INVALID) from None
            call.confirmation = "passed"
        active_access.set(context)
        request_context.result_scope.set(decision.result_scope)
        request_context.write_evidence.set(call.evidence)
        call.stage = "execution"
        call.state = ExecutionState.UNKNOWN
