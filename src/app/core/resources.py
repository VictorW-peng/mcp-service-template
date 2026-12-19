"""Lifecycle registry for optional internal clients."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
import inspect
from typing import Any


LifecycleCallback = Callable[[], Awaitable[None] | None]


class CapabilityDisabledError(RuntimeError):
    def __init__(self, name: str) -> None:
        super().__init__(f"capability is disabled: {name}")


class CapabilityNotReadyError(RuntimeError):
    def __init__(self, name: str) -> None:
        super().__init__(f"capability is not ready: {name}")


class CapabilityStartupError(RuntimeError):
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
    start: LifecycleCallback
    close: LifecycleCallback
    value: Any = None
    status: CapabilityStatus = CapabilityStatus.CONFIGURED
    started: bool = False
    startup_failed: bool = False
    error: str | None = None


class AppResources:
    """Own selected internal clients without exposing them as MCP tools."""

    def __init__(self) -> None:
        self._entries: OrderedDict[str, _ResourceEntry] = OrderedDict()

    def register(
        self,
        name: str,
        *,
        enabled: bool,
        start: LifecycleCallback,
        close: LifecycleCallback,
        value: Any = None,
    ) -> None:
        if name in self._entries:
            raise ValueError(f"resource already registered: {name}")
        self._entries[name] = _ResourceEntry(
            enabled=enabled,
            start=start,
            close=close,
            value=value,
            status=CapabilityStatus.CONFIGURED if enabled else CapabilityStatus.DISABLED,
        )

    async def start(self) -> None:
        """Start enabled resources in registration order and isolate failures."""
        for entry in self._entries.values():
            if not entry.enabled or entry.started:
                continue
            try:
                await self._invoke(entry.start)
            except Exception as exc:  # noqa: BLE001 - health must isolate independent clients
                try:
                    await self._invoke(entry.close)
                except Exception:
                    pass  # Preserve the sanitized startup failure and close other clients later.
                entry.status = CapabilityStatus.ERROR
                entry.startup_failed = True
                entry.error = f"{type(exc).__name__}: capability failed to start"
                continue
            entry.startup_failed = False
            entry.started = True
            entry.status = CapabilityStatus.READY
            entry.error = None

    async def close(self) -> None:
        """Close successfully started resources in reverse registration order."""
        for entry in reversed(tuple(self._entries.values())):
            if not entry.started:
                continue
            try:
                await self._invoke(entry.close)
                entry.status = CapabilityStatus.CONFIGURED
            except Exception as exc:  # noqa: BLE001 - continue closing unrelated clients
                entry.status = CapabilityStatus.ERROR
                entry.error = f"{type(exc).__name__}: capability failed to close"
            finally:
                entry.started = False

    def statuses(self) -> dict[str, str]:
        return {name: entry.status.value for name, entry in self._entries.items()}

    def error_message(self, name: str) -> str | None:
        return self._entries[name].error

    def get(self, name: str) -> Any:
        """Return a registered client for injection into a business service."""
        entry = self._entries[name]
        if not entry.enabled:
            raise CapabilityDisabledError(name)
        if entry.startup_failed:
            raise CapabilityStartupError(name)
        if not entry.started or entry.status != CapabilityStatus.READY or entry.value is None:
            raise CapabilityNotReadyError(name)
        return entry.value

    @staticmethod
    async def _invoke(callback: LifecycleCallback) -> None:
        result = callback()
        if inspect.isawaitable(result):
            await result
