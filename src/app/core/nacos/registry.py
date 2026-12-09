"""Coordinates one registration attempt against Nacos."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence

from app.core.config import Settings, nacos_problems
from app.core.nacos.client import NacosAiClient, build_nacos_client
from app.core.nacos.contract import ToolSpec, contracts_match, describe_contract_difference
from app.core.nacos.errors import (
    NacosConfigError,
    NacosConflictError,
    NacosRegistrationError,
    NacosUnavailableError,
)

logger = logging.getLogger(__name__)

ToolProvider = Callable[[], Awaitable[Sequence[ToolSpec]]]
ClientFactory = Callable[[Settings], NacosAiClient]


def _protocols_compatible(existing: str) -> bool:
    normalized = existing.strip().lower().replace("_", "-")
    return normalized in {"", "http", "streamable", "streamable-http"}


class NacosRegistry:
    """Register the local tool contract and runtime endpoint once per process."""

    def __init__(
        self,
        *,
        settings: Settings,
        service_name: str,
        service_version: str,
        description: str,
        tool_provider: ToolProvider,
        client_factory: ClientFactory = build_nacos_client,
    ) -> None:
        self._settings = settings
        self._service_name = service_name
        self._service_version = service_version
        self._description = description
        self._tool_provider = tool_provider
        self._client_factory = client_factory
        self._client: NacosAiClient | None = None
        self.tools: tuple[ToolSpec, ...] = ()

    async def start(self) -> None:
        if not self._settings.nacos_enabled:
            return
        problems = nacos_problems(self._settings)
        if problems:
            raise NacosConfigError("配置不完整：" + "；".join(problems))

        self.tools = tuple(await self._tool_provider())
        client = self._client_factory(self._settings)
        try:
            existing = await client.get_mcp_server(self._service_name, self._service_version)
            if existing is None:
                await client.release_mcp_server(
                    self._service_name,
                    self._service_version,
                    self._description,
                    self.tools,
                )
            elif not _protocols_compatible(existing.protocol):
                raise NacosConflictError(
                    f"版本 {self._service_version} 已存在，协议为 {existing.protocol}；"
                    "请提升 APP__SERVICE_VERSION 或恢复原协议"
                )
            elif not contracts_match(existing.tools, self.tools):
                raise NacosConflictError(
                    f"版本 {self._service_version} 已存在且工具契约不一致："
                    f"{describe_contract_difference(existing.tools, self.tools)}；"
                    "请提升 APP__SERVICE_VERSION"
                )
            await client.register_endpoint(
                self._service_name,
                self._service_version,
                self._settings.nacos_public_host.strip(),
                self._settings.nacos_endpoint_port,
            )
        except Exception as exc:
            await self._safe_shutdown(client)
            if isinstance(exc, NacosRegistrationError):
                logger.warning("Nacos registration failed (%s)", exc.category)
                raise
            logger.warning("Nacos registration failed (%s)", type(exc).__name__)
            raise NacosUnavailableError(str(exc)) from exc

        self._client = client
        logger.info(
            "Nacos registration ready: service=%s version=%s endpoint=%s:%s tools=%d",
            self._service_name,
            self._service_version,
            self._settings.nacos_public_host,
            self._settings.nacos_endpoint_port,
            len(self.tools),
        )

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.shutdown()

    async def _safe_shutdown(self, client: NacosAiClient) -> None:
        try:
            await client.shutdown()
        except Exception as exc:  # noqa: BLE001 - keep the registration failure visible
            logger.warning("Nacos client shutdown after failure failed: %s", type(exc).__name__)
