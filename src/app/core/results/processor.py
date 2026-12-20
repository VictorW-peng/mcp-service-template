"""One request-scoped result processor: validate, narrow, limit and render."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal

from jsonschema import Draft202012Validator
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ValidationError

from app.core import request_context
from app.core.execution.errors import DependencyError, ExecutionState
from app.core.resources import CapabilityUnavailableError
from app.core.results.errors import (
    BusinessError,
    PublicErrorCode,
    ToolFailure,
    business_failure,
    capability_unavailable_failure,
    dependency_failure,
    invalid_argument_failure,
    internal_failure,
    output_too_large_failure,
    with_execution_state,
)
from app.core.results.limits import (
    canonical_json,
    longest_fitting_prefix,
    rebuild_list_result,
    result_size,
)
from app.core.results.models import ListResult, TruncationReason
from app.core.results.output import (
    OutputContext,
    check_timezone_aware_times,
    validate_public_model,
    validated_schema,
)
from app.core.results.policy import ResultPolicy, ToolResultPolicy

_MAX_PUBLIC_MESSAGE_LENGTH = 300
_GENERIC_LIMIT_MESSAGE = "查询结果超出允许的交付范围。"


@dataclass(slots=True)
class ResultCallState:
    """Call-local phase state. Never shared between concurrent invocations."""

    request_id: str
    # Existing transport correlation value, kept only for internal tracing. It is
    # never used as the public identity and never accepted from tool arguments.
    http_request_id: str | None = None
    statistics: dict | None = None
    phase: Literal["strict_input", "sdk_input", "business", "output", "delivery"] = (
        "strict_input"
    )


_CALL_STATE: ContextVar[ResultCallState | None] = ContextVar(
    "mcp_result_call_state", default=None
)


@contextmanager
def bind_result_call(
    request_id: str, http_request_id: str | None = None
) -> Generator[ResultCallState]:
    """Bind both public identity and phase state for exactly one invocation."""
    with request_context.result_call(request_id):
        state = ResultCallState(request_id=request_id, http_request_id=http_request_id)
        token = _CALL_STATE.set(state)
        try:
            yield state
        finally:
            _CALL_STATE.reset(token)


def current_result_call() -> ResultCallState:
    state = _CALL_STATE.get()
    if state is None:
        raise RuntimeError("no active result tool call")
    return state


def _only_redacted(before, after) -> bool:
    """Schema validation decides nullability. Only object fields may be hidden."""
    if type(before) is not type(after):
        return False
    if isinstance(before, dict):
        return after.keys() == before.keys() and all(
            value is None
            or _only_redacted(before[key], value)
            for key, value in after.items()
        )
    if isinstance(before, list):
        return len(before) == len(after) and all(
            _only_redacted(a, b) for a, b in zip(before, after)
        )
    return before == after


class ResultProcessor:
    """A stateless service that turns one declared business value into a public result."""

    def __init__(
        self,
        *,
        tool_name: str,
        model: type[BaseModel],
        policy: ToolResultPolicy,
        application_policy: ResultPolicy,
        input_fields: tuple[str, ...],
        schema: dict[str, Any],
    ) -> None:
        self.tool_name = tool_name
        self.model = model
        self.policy = policy
        self.input_fields = input_fields
        self.schema = schema
        self._validator = Draft202012Validator(schema)
        if policy.max_output_bytes is not None:
            if policy.max_output_bytes > application_policy.max_output_bytes:
                raise ValueError("tool result policy cannot widen the module or application limit")
            self.max_output_bytes = policy.max_output_bytes
        else:
            self.max_output_bytes = application_policy.max_output_bytes

    # ------------------------------------------------------------------ failures
    @staticmethod
    def error_result(failure: ToolFailure, request_id: str) -> CallToolResult:
        """Build the one bounded, safe failure response shape for a result-enabled tool."""
        detail = {
            "code": failure.code.value,
            "execution_state": failure.execution_state.value,
            "request_id": request_id,
            "business_code": failure.business_code,
        }
        return CallToolResult(
            content=[TextContent(type="text", text=failure.public_message)],
            isError=True,
            _meta={"app/tool_error": detail},
        )

    def input_failure(self) -> ToolFailure:
        return invalid_argument_failure(self.input_fields)

    def classify(self, error: BaseException, *, phase: str) -> ToolFailure:
        """Map an internal exception to a safe public failure without copying raw text."""
        if isinstance(error, ToolFailure):
            return error
        if isinstance(error, DependencyError):
            return dependency_failure(error)
        if isinstance(error, BusinessError):
            return business_failure(error)
        if isinstance(error, CapabilityUnavailableError):
            state = getattr(error, "execution_state", ExecutionState.UNKNOWN)
            if not isinstance(state, ExecutionState):
                state = ExecutionState.UNKNOWN
            return capability_unavailable_failure(state)
        if phase in ("strict_input", "sdk_input"):
            return self.input_failure()
        if isinstance(error, TimeoutError):
            return ToolFailure(
                PublicErrorCode.DEPENDENCY_TIMEOUT,
                "依赖调用超时，无法确认上游执行结果。执行结果未知，请勿自动重试。",
                ExecutionState.UNKNOWN,
            )
        if phase in ("output", "delivery"):
            return internal_failure(ExecutionState.COMPLETED)
        return internal_failure()

    # ------------------------------------------------------------------ success
    def process(self, value: object) -> CallToolResult:
        """Validate, narrow, limit and render one successful result. Raises ToolFailure."""
        try:
            result = self._validated_value(value)
            result = self._apply_output_policy(result)
            result = self._apply_query_limits(result)
            result = self._fit_size(result)
            return self._final_render(result)
        except Exception as exc:
            failure = self.classify(exc, phase="output")
            raise with_execution_state(failure, ExecutionState.COMPLETED) from None

    def _validated_value(self, value: object) -> BaseModel:
        if isinstance(value, self.model):
            source = value
        else:
            try:
                source = self.model.model_validate(value)
            except Exception:
                raise internal_failure(ExecutionState.COMPLETED) from None
        try:
            # serialize_as_any exposes fields added by an unregistered subclass instead
            # of silently serializing only the declared parent schema.
            raw = source.model_dump(mode="json", by_alias=True, serialize_as_any=True)
            text = canonical_json(raw)
        except Exception:
            raise internal_failure(ExecutionState.COMPLETED) from None
        if list(self._validator.iter_errors(raw)):
            raise internal_failure(ExecutionState.COMPLETED)
        try:
            canonical = self.model.model_validate_json(text)
        except ValidationError:
            raise internal_failure(ExecutionState.COMPLETED) from None
        try:
            check_timezone_aware_times(canonical, self.model)
        except ValueError:
            raise internal_failure(ExecutionState.COMPLETED) from None
        if getattr(canonical, "result_meta").request_id != current_result_call().request_id:
            raise internal_failure(ExecutionState.COMPLETED)
        return canonical

    def _apply_output_policy(self, result: BaseModel) -> BaseModel:
        policy = self.policy.output_policy
        if policy is None:
            return result
        state = current_result_call()
        context = OutputContext(
            tool_name=self.tool_name,
            request_id=state.request_id,
            scope=request_context.result_scope.get(),
        )
        before = result.model_dump(mode="json", by_alias=False)
        narrowed = policy.apply(result, context)
        if not isinstance(narrowed, self.model):
            raise internal_failure(ExecutionState.COMPLETED)
        checked = self._validated_value(narrowed)
        after = checked.model_dump(mode="json", by_alias=False)
        if isinstance(checked, ListResult) and any(
            before[key] != after.get(key) for key in ("count", "total", "truncated", "truncation_reason")
        ):
            raise internal_failure(ExecutionState.COMPLETED)
        if before["result_meta"] != after["result_meta"] or not _only_redacted(before, after):
            raise internal_failure(ExecutionState.COMPLETED)
        return checked

    def _apply_query_limits(self, result: BaseModel) -> BaseModel:
        if not isinstance(result, ListResult):
            return result
        limits = self.policy.query_limits
        if limits is None:
            if result.truncated:
                raise ToolFailure(
                    PublicErrorCode.LIMIT_EXCEEDED,
                    _GENERIC_LIMIT_MESSAGE,
                    ExecutionState.COMPLETED,
                )
            return result
        if result.truncated and result.count == 0:
            raise internal_failure(ExecutionState.COMPLETED)
        if result.count > limits.max_rows:
            if limits.overflow_mode == "reject":
                raise ToolFailure(
                    PublicErrorCode.LIMIT_EXCEEDED,
                    _GENERIC_LIMIT_MESSAGE,
                    ExecutionState.COMPLETED,
                )
            result = rebuild_list_result(
                result,
                items=result.items[: limits.max_rows],
                truncated=True,
                truncation_reason=TruncationReason.ROW_LIMIT,
            )
        if result.truncated and limits.overflow_mode == "reject":
            raise ToolFailure(
                PublicErrorCode.LIMIT_EXCEEDED,
                _GENERIC_LIMIT_MESSAGE,
                ExecutionState.COMPLETED,
            )
        if result.truncated and result.count == 0:
            raise internal_failure(ExecutionState.COMPLETED)
        return result

    def _call_result(self, result: BaseModel, text: str | None = None) -> CallToolResult:
        content: list[TextContent] = []
        if text:
            content = [TextContent(type="text", text=text)]
        return CallToolResult(
            content=content,
            structuredContent=result.model_dump(mode="json", by_alias=True),
            isError=False,
        )

    def _fits(self, result: BaseModel) -> bool:
        return result_size(self._call_result(result)) <= self.max_output_bytes

    def _can_truncate_by_size(self) -> bool:
        limits = self.policy.query_limits
        return limits is not None and limits.overflow_mode == "truncate"

    def _fit_size(self, result: BaseModel) -> BaseModel:
        if self._fits(result):
            return result
        if not isinstance(result, ListResult) or not self._can_truncate_by_size():
            raise output_too_large_failure()
        if result.count < 1:
            raise output_too_large_failure()

        def fits(prefix: int) -> bool:
            if prefix >= result.count:
                # The complete candidate was just measured and did not fit.
                return False
            candidate = rebuild_list_result(
                result,
                items=result.items[:prefix],
                truncated=True,
                truncation_reason=TruncationReason.SIZE_LIMIT,
            )
            return self._fits(candidate)

        prefix = longest_fitting_prefix(result.count, fits)
        if prefix is None:
            raise output_too_large_failure()
        return rebuild_list_result(
            result,
            items=result.items[:prefix],
            truncated=True,
            truncation_reason=TruncationReason.SIZE_LIMIT,
        )

    def _final_render(self, result: BaseModel) -> CallToolResult:
        base = self._call_result(result)
        if result_size(base) > self.max_output_bytes:
            raise output_too_large_failure()
        rendered = base
        if self.policy.summary_builder is not None:
            try:
                text = self.policy.summary_builder(result.model_copy(deep=True))
            except Exception:
                raise internal_failure(ExecutionState.COMPLETED) from None
            if not isinstance(text, str):
                raise internal_failure(ExecutionState.COMPLETED)
            text = text.strip()
            if text:
                candidate = self._call_result(result, text)
                if result_size(candidate) <= self.max_output_bytes:
                    rendered = candidate
        size = result_size(rendered)
        if size > self.max_output_bytes:
            raise output_too_large_failure()
        if list(self._validator.iter_errors(rendered.structuredContent)):
            raise internal_failure(ExecutionState.COMPLETED)
        key = self.model.model_fields["result_meta"].serialization_alias or "result_meta"
        body = rendered.structuredContent
        if body is None or body[key]["request_id"] != current_result_call().request_id:
            raise internal_failure(ExecutionState.COMPLETED)
        statistics = {"output_bytes":size}
        if isinstance(result,ListResult):
            statistics.update(item_count=result.count,truncated=result.truncated,
                truncation_reason=result.truncation_reason.value if result.truncation_reason else None)
        current_result_call().statistics=statistics
        return rendered


def build_result_processor(
    *,
    tool_name: str,
    model: type[BaseModel],
    policy: ToolResultPolicy,
    application_policy: ResultPolicy,
    input_fields: tuple[str, ...],
) -> ResultProcessor:
    """Validate one registration-time policy/model combination before any call."""
    validate_public_model(model)
    is_list = issubclass(model, ListResult)
    if policy.query_limits is not None and not is_list:
        raise ValueError("query_limits is only valid for a named ListResult subclass")
    if policy.max_output_bytes is not None:
        if policy.max_output_bytes > application_policy.max_output_bytes:
            raise ValueError("tool result policy cannot widen the application result limit")
    schema = validated_schema(model)
    return ResultProcessor(
        tool_name=tool_name,
        model=model,
        policy=policy,
        application_policy=application_policy,
        input_fields=input_fields,
        schema=schema,
    )
