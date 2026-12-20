"""Preserve SDK tool metadata while limiting public failures to safe messages."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import wraps
import inspect
import logging
from uuid import uuid4

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.shared.exceptions import UrlElicitationRequiredError
from mcp.types import ToolAnnotations
from pydantic import ValidationError

from app.core.access.context import AccessCall, AccessFacts, access_call, isolated_call
from app.core.access.control import AccessControl, denied
from app.core.access.models import OperationConflictError
from app.core.access.policy import ToolAccessPolicy, validate_access
from app.core.execution.errors import DependencyError, ExecutionState
from app.core.results.errors import (
    PublicErrorCode,
    internal_failure,
    with_execution_state,
)
from app.core.resources import CapabilityUnavailableError
from app.core.request_context import request_id as transport_request_id
from app.core.results.output import return_model_for
from app.core.results.policy import ResultPolicy, ToolResultPolicy
from app.core.results.processor import (
    ResultProcessor,
    bind_result_call,
    build_result_processor,
    current_result_call,
)


class PublicToolError(RuntimeError):
    """An adapter has explicitly translated a failure into a safe public message."""


@dataclass(frozen=True)
class _StrictInput:
    allowed: frozenset[str]
    string_fields: frozenset[str]


class ServiceMCP(FastMCP):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.policies: dict[str, ToolAccessPolicy] = {}
        self._access: AccessControl | None = None
        self._strict_inputs: dict[str, _StrictInput] = {}
        self._result_processors: dict[str, ResultProcessor] = {}

    def enable_strict_input(
        self, name: str, allowed: frozenset[str], string_fields: frozenset[str]
    ) -> None:
        self._strict_inputs[name] = _StrictInput(allowed, string_fields)

    def enable_result_processing(self, name: str, processor: ResultProcessor) -> None:
        self._result_processors[name] = processor

    def _strict_arguments_ok(self, arguments, spec: _StrictInput) -> bool:
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            return False
        if set(arguments) - spec.allowed:
            return False
        for name in spec.string_fields:
            if name in arguments and not isinstance(arguments[name], str):
                return False
        return True

    async def _call_legacy_tool(self, name, arguments):
        spec = self._strict_inputs.get(name)
        if spec is not None and not self._strict_arguments_ok(arguments, spec):
            raise ToolError("Invalid tool arguments") from None
        try:
            return await super().call_tool(name, arguments)
        except ToolError as exc:
            # FastMCP wraps both validation failures and tool exceptions with their raw input.
            cause = exc.__cause__
            if isinstance(cause, (PublicToolError, CapabilityUnavailableError)):
                raise ToolError(str(cause)) from None
            if isinstance(cause, ValidationError):
                raise ToolError("Invalid tool arguments") from None
            raise ToolError("Tool unavailable or execution failed") from None

    def configure_access(self, settings, verifier):
        if self.policies:
            self._access = AccessControl(settings, verifier, self.policies.values())

    @property
    def access(self) -> AccessControl:
        if self._access is None:
            raise internal_failure(ExecutionState.NOT_SENT)
        return self._access

    def call_metadata(self):
        try:
            meta = self.get_context().request_context.meta
        except (ValueError, LookupError):
            return {}
        return (meta.model_extra or {}) if meta is not None else {}

    def observe_access(self, facts: AccessFacts) -> None:
        """Internal hook for terminal observation. Never receives request payloads."""

    async def call_tool(self, name, arguments):
        processor = self._result_processors.get(name)
        call = AccessCall(uuid4().hex)
        policy = self.policies.get(name)
        with isolated_call(call):
            if processor is None:
                return await self._call_legacy_tool(name, arguments)
            with bind_result_call(call.request_id, transport_request_id.get()) as state:
                logging.getLogger("app.result_tools").debug(
                    "result call name=%s request_id=%s http_request_id=%s",
                    name,
                    call.request_id,
                    state.http_request_id,
                )
                try:
                    if policy:
                        await self.access.authenticate(
                            call, policy, self.call_metadata(), arguments
                        )
                    spec = self._strict_inputs.get(name)
                    if spec is not None and not self._strict_arguments_ok(arguments, spec):
                        raise processor.input_failure()
                    state.phase = "sdk_input"
                    result = await super().call_tool(name, arguments)
                    call.stage = ""
                    call.state = ExecutionState.COMPLETED
                    return result
                except Exception as exc:
                    cause = exc.__cause__ if isinstance(exc, ToolError) else None
                    error = cause if cause is not None else exc
                    if isinstance(error, UrlElicitationRequiredError):
                        call.stage = "protocol"
                        raise
                    failure = processor.classify(error, phase=state.phase)
                    if call.evidence is not None and state.phase in (
                        "business",
                        "output",
                        "delivery",
                    ):
                        evidence = call.evidence.finish()
                        if evidence is not ExecutionState.NOT_SENT:
                            failure = with_execution_state(failure, evidence)
                    call.code = failure.code.value
                    call.state = failure.execution_state
                    return processor.error_result(failure, call.request_id)
                finally:
                    if policy:
                        if call.evidence:
                            evidence = call.evidence.finish()
                            if (
                                state.phase == "business"
                                and not call.code
                                and (
                                    evidence is not ExecutionState.NOT_SENT
                                    or call.evidence.cancelled_before_dispatch
                                )
                            ):
                                call.state = evidence
                        try:
                            self.observe_access(call.snapshot())
                        except Exception:
                            logging.getLogger("app.access").warning(
                                "Access observation unavailable"
                            )


class DuplicateToolError(ValueError):
    pass


@dataclass(frozen=True)
class ToolMetadata:
    """The declared safety hints of one tool; hints do not grant permissions."""

    read_only: bool
    idempotent: bool | None = None
    destructive: bool | None = None
    open_world: bool | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.read_only, bool):
            raise ValueError("read_only metadata must be a boolean")
        for field in ("idempotent", "destructive", "open_world"):
            value = getattr(self, field)
            if value is not None and not isinstance(value, bool):
                raise ValueError(f"{field} metadata must be a boolean")
        if self.read_only:
            if self.destructive is True:
                raise ValueError("a read-only tool cannot be destructive")
            if self.idempotent is False:
                raise ValueError("a read-only tool must be idempotent")
        elif self.idempotent is None or self.destructive is None:
            raise ValueError("a write tool must declare idempotent and destructive metadata")

    def mcp_annotations(self) -> ToolAnnotations:
        """Return the standard MCP annotations generated from these hints."""
        destructive = False if self.read_only else self.destructive
        idempotent = True if self.read_only else self.idempotent
        return ToolAnnotations(
            readOnlyHint=self.read_only,
            destructiveHint=destructive,
            idempotentHint=idempotent,
            openWorldHint=self.open_world,
        )


class ToolRegistry:
    def __init__(
        self,
        mcp: ServiceMCP,
        owner: str,
        owners: dict[str, str],
        *,
        results: ResultPolicy | None = None,
    ) -> None:
        self._mcp = mcp
        self._owner = owner
        self._owners = owners
        self._results = results if results is not None else ResultPolicy()

    def _wrap_result_tool(self, fn, processor: ResultProcessor, access):
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            state = current_result_call()
            call = access_call.get()
            if access:
                await self._mcp.access.authorize(
                    call, access, processor.tool_name,
                    {key: kwargs[key] for key in processor.input_fields if key in kwargs},
                    self._mcp.call_metadata()
                )
            state.phase = "business"
            try:
                value = fn(*args, **kwargs)
                if inspect.isawaitable(value):
                    value = await value
                if call.evidence and call.evidence.state is not ExecutionState.COMPLETED:
                    raise internal_failure()
                state.phase = "output"
                call.stage = "output_processing"
                call.state = ExecutionState.COMPLETED
                result = processor.process(value)
                state.phase = "delivery"
                call.stage = "protocol"
                return result
            except OperationConflictError:
                if (
                    state.phase == "business"
                    and call.evidence
                    and call.evidence.state is ExecutionState.NOT_SENT
                ):
                    raise denied(PublicErrorCode.OPERATION_CONFLICT) from None
                raise internal_failure() from None
            except UrlElicitationRequiredError:
                raise
            except Exception as exc:
                if state.phase == "business" and isinstance(
                    exc, (DependencyError, CapabilityUnavailableError)
                ):
                    call.stage = "dependency"
                raise processor.classify(exc, phase=state.phase) from None

        return wrapper

    def tool(
        self,
        name: str | None = None,
        *,
        metadata: ToolMetadata | None = None,
        description: str | None = None,
        strict_input: bool = False,
        access: ToolAccessPolicy | None = None,
        result: ToolResultPolicy | None = None,
        **options,
    ):
        def register(fn):
            public = name or fn.__name__
            if public in self._owners:
                raise DuplicateToolError(
                    f"duplicate tool: {public} ({self._owners[public]}, {self._owner})"
                )
            if not isinstance(metadata, ToolMetadata):
                raise ValueError(f"tool {public} must declare metadata=ToolMetadata(read_only=...)")
            if "annotations" in options:
                raise ValueError(
                    f"tool {public} cannot set raw annotations; use ToolMetadata instead"
                )
            text = description if description is not None else inspect.getdoc(fn)
            if text is None or not text.strip():
                raise ValueError(f"tool {public} needs a non-empty description or docstring")
            if not isinstance(strict_input, bool):
                raise ValueError(f"tool {public} strict_input must be a boolean")

            validate_access(access, metadata)
            effective_result = ToolResultPolicy() if access and result is None else result
            wrapped = fn
            processor = None
            if effective_result is not None:
                if not isinstance(effective_result, ToolResultPolicy):
                    raise ValueError(f"tool {public} result must be a ToolResultPolicy")
                if options.get("structured_output") is not True:
                    raise ValueError(f"tool {public} result policy requires structured_output=True")
                try:
                    model = return_model_for(fn)
                    processor = build_result_processor(
                        tool_name=public,
                        model=model,
                        policy=effective_result,
                        application_policy=self._results,
                        input_fields=(),
                    )
                except ValueError as exc:
                    raise ValueError(f"tool {public}: {exc}") from None
                wrapped = self._wrap_result_tool(fn, processor, access)

            self._mcp.add_tool(
                wrapped,
                name=public,
                description=f"{text.strip()}\n\n维护模块：{self._owner}",
                annotations=metadata.mcp_annotations(),
                **options,
            )
            self._owners[public] = self._owner
            if access:
                self._mcp.policies[public] = access
            if strict_input or access:
                self._enable_strict_input(public)
            if processor is not None:
                tool = self._mcp._tool_manager.get_tool(public)
                if tool is None:
                    raise RuntimeError(f"registered tool is unavailable: {public}")
                if tool.output_schema != processor.schema:
                    raise ValueError(f"tool {public} outputSchema does not match its return model")
                processor.input_fields = tuple(tool.parameters.get("properties", {}))
                self._mcp.enable_result_processing(public, processor)
            return wrapped

        return register

    def _enable_strict_input(self, public: str) -> None:
        tool = self._mcp._tool_manager.get_tool(public)
        if tool is None:
            raise RuntimeError(f"registered tool is unavailable: {public}")
        properties = dict(tool.parameters.get("properties", {}))
        tool.parameters["additionalProperties"] = False
        string_fields = frozenset(
            name
            for name, schema in properties.items()
            if isinstance(schema, dict) and schema.get("type") == "string"
        )
        self._mcp.enable_strict_input(public, frozenset(properties), string_fields)
