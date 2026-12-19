"""Lifecycle registry for optional internal clients."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
import inspect
import re
from typing import Any, Protocol

from app.core.execution.errors import ExecutionState
from app.core.execution.policy import ExecutionPolicy


LifecycleCallback = Callable[[], Awaitable[None] | None]


class ManagedClient(Protocol):
    def start(self) -> Awaitable[None] | None: ...
    def close(self) -> Awaitable[None] | None: ...


class DuplicateResourceError(ValueError):
    pass


class CapabilityUnavailableError(RuntimeError):
    execution_state = ExecutionState.NOT_SENT


class CapabilityDisabledError(CapabilityUnavailableError):
    def __init__(self, name: str) -> None:
        super().__init__(f"capability is disabled: {name}")


class CapabilityNotReadyError(CapabilityUnavailableError):
    def __init__(self, name: str) -> None:
        super().__init__(f"capability is not ready: {name}")


class CapabilityStartupError(CapabilityUnavailableError):
    """An enabled client failed to initialize. Never expose the underlying exception."""

    def __init__(self, name: str) -> None:
        super().__init__(f"capability failed to start: {name}")


class CapabilityStatus(str, Enum):
    """Stable health states exposed for registered capabilities."""

    DISABLED = "disabled"
    CONFIGURED = "configured"
    READY = "ready"
    ERROR = "error"


@dataclass
class _ResourceEntry:
    enabled: bool
    start: LifecycleCallback | None = None
    close: LifecycleCallback | None = None
    factory: Callable[[], ManagedClient] | None = None
    required: bool | None = None
    value: Any = None
    status: CapabilityStatus = CapabilityStatus.CONFIGURED
    startup_failed: bool = False
    error: str | None = None


class AppResources:
    """Own selected internal clients without exposing them as MCP tools."""

    def __init__(self) -> None:
        self._entries: dict[str, _ResourceEntry] = {}
        self._closing = False

    def register(
        self,
        name: str,
        *,
        enabled: bool,
        start: LifecycleCallback | None = None,
        close: LifecycleCallback | None = None,
        factory: Callable[[], ManagedClient] | None = None,
        required: bool | None = None,
        value: Any = None,
    ) -> None:
        if name in self._entries:
            raise DuplicateResourceError(f"resource already registered: {name}")
        if factory is None and (start is None or close is None):
            raise ValueError(f"missing lifecycle callbacks: {name}")
        if factory is not None and (start or close or value is not None):
            raise ValueError(f"conflicting resource declarations: {name}")
        self._entries[name] = _ResourceEntry(
            enabled=enabled,
            start=start,
            close=close,
            value=value,
            factory=factory,
            required=required,
            status=CapabilityStatus.CONFIGURED if enabled else CapabilityStatus.DISABLED,
        )

    async def start(self) -> None:
        self._closing = False
        for name, entry in self._entries.items():
            if entry.status == CapabilityStatus.ERROR and entry.required:
                await self.close()
                raise CapabilityStartupError(name)
            if entry.status != CapabilityStatus.CONFIGURED:
                continue
            try:
                if entry.factory is not None:
                    entry.value = entry.factory()
                    await self._invoke(entry.value.start)
                else:
                    await self._invoke(entry.start)
            except BaseException as exc:
                await self._release(entry)
                entry.status = CapabilityStatus.ERROR
                entry.startup_failed = True
                entry.error = "capability failed to start"
                if not isinstance(exc, Exception):
                    await self.close()
                    raise
                if entry.required:
                    await self.close()
                    raise CapabilityStartupError(name) from None
                continue
            entry.status = CapabilityStatus.READY

    async def _release(self, entry: _ResourceEntry) -> None:
        entry.status = CapabilityStatus.CONFIGURED
        try:
            if entry.factory is None:
                await self._invoke(entry.close)
            elif entry.value is not None:
                await self._invoke(entry.value.close)
        except Exception:
            entry.status = CapabilityStatus.ERROR
            entry.error = "capability failed to close"
        finally:
            if entry.factory is not None:
                entry.value = None

    async def close(self) -> None:
        self._closing = True
        for entry in reversed(self._entries.values()):
            if entry.status == CapabilityStatus.READY:
                await self._release(entry)

    def ready(self) -> bool:
        return all(
            entry.status in (CapabilityStatus.READY, CapabilityStatus.DISABLED)
            or (entry.required is False and entry.startup_failed)
            for entry in self._entries.values()
        )

    def __contains__(self, name: str) -> bool:
        return name in self._entries

    def statuses(self) -> dict[str, str]:
        return {name: entry.status.value for name, entry in self._entries.items()}

    def error_message(self, name: str) -> str | None:
        return self._entries[name].error

    def get(self, name: str) -> Any:
        """Return a registered client for injection into a business service."""
        entry = self._entries[name]
        if not entry.enabled:
            raise CapabilityDisabledError(name)
        if self._closing:
            raise CapabilityNotReadyError(name)
        if entry.startup_failed:
            raise CapabilityStartupError(name)
        if entry.status != CapabilityStatus.READY or entry.value is None:
            raise CapabilityNotReadyError(name)
        return entry.value

    @staticmethod
    async def _invoke(callback: LifecycleCallback | None) -> None:
        if callback is None:
            return
        result = callback()
        if inspect.isawaitable(result):
            await result


class ResourceRegistry:
    """Registration only. Names include the shared or private namespace."""

    def __init__(
        self,
        owner: str,
        resources: AppResources,
        *,
        execution: ExecutionPolicy | None = None,
        environment: str = "local",
    ) -> None:
        self._owner = owner
        self._resources = resources
        self.execution = execution if execution is not None else ExecutionPolicy()
        self.environment = environment

    def register(
        self,
        name: str,
        *,
        factory: Callable[[], ManagedClient],
        required: bool,
        enabled: bool = True,
    ) -> None:
        if not re.fullmatch(rf"{self._owner}\.[a-z][a-z0-9_]*", name):
            raise ValueError(f"invalid resource for {self._owner}: {name}")
        self._resources.register(name, factory=factory, enabled=enabled, required=required)


class ResourceAccess:
    def __init__(self, owner: str, shared: tuple[str, ...], resources: AppResources) -> None:
        self._owner = owner
        self._resources = resources
        self._shared = frozenset(shared)
        for name in shared:
            if not name.startswith("shared.") or name not in resources:
                raise ValueError(f"invalid shared resource for {owner}: {name}")

    def provider(self, name: str) -> Callable[[], Any]:
        if (name not in self._shared and not name.startswith(f"{self._owner}.")) or (
            name not in self._resources
        ):
            raise ValueError(f"unknown or forbidden resource for {self._owner}: {name}")
        return lambda: self._resources.get(name)
