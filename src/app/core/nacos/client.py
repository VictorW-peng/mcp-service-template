"""Adapter over nacos-sdk-python; the SDK is imported lazily so local runs need no Nacos client."""

from __future__ import annotations

import logging
from typing import Any, Protocol, Sequence

from app.core.config import Settings
from app.core.nacos.contract import Endpoint, ServerDefinition
from app.core.nacos.errors import (
    NacosAuthError,
    NacosConflictError,
    NacosInvalidError,
    NacosRegistrationError,
    NacosUnavailableError,
)
from app.core.tool_contract import ToolSpec

logger = logging.getLogger(__name__)

PROTOCOL = "streamable-http"


class NacosAiClient(Protocol):
    """The registration operations this application needs."""

    async def get_mcp_server(self, name: str, version: str) -> ServerDefinition | None: ...

    async def release_mcp_server(
        self, name: str, version: str, description: str, tools: Sequence[ToolSpec]
    ) -> None: ...

    async def register_endpoint(self, name: str, version: str, address: str, port: int) -> None: ...

    async def shutdown(self) -> None: ...


def _value(obj: Any, *names: str, default: Any = None) -> Any:
    """Read a field from either a pydantic model or a plain mapping."""
    if obj is None:
        return default
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            value = getattr(obj, name)
            if value is not None:
                return value
    return default


def _is_not_found(exc: Exception) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(token in text for token in ("not found", "not exist", "no such", "404"))


def _classify(exc: Exception) -> NacosRegistrationError:
    text = f"{type(exc).__name__}: {exc}".lower()
    if any(token in text for token in ("auth", "login", "unauthorized", "forbidden", "401", "403")):
        return NacosAuthError(str(exc))
    if any(token in text for token in ("not compatible", "incompatible", "conflict", "already exists")):
        return NacosConflictError(str(exc))
    if any(token in text for token in ("invalid", "bad request", "schema", "400")):
        return NacosInvalidError(str(exc))
    return NacosUnavailableError(str(exc))


class SdkNacosAiClient:
    """NacosAIService-backed client. Construction never touches the network."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._service = None

    async def _ai(self):
        if self._service is not None:
            return self._service
        try:
            from v2.nacos import ClientConfigBuilder, GRPCConfig
            from v2.nacos.ai.nacos_ai_service import NacosAIService

            builder = (
                ClientConfigBuilder()
                .server_address(self._settings.nacos_server_addr)
                .namespace_id(self._settings.nacos_namespace)
                .grpc_config(GRPCConfig(grpc_timeout=int(self._settings.nacos_timeout_seconds * 1000)))
            )
            if self._settings.nacos_username:
                builder = builder.username(self._settings.nacos_username)
            if self._settings.nacos_password_value:
                builder = builder.password(self._settings.nacos_password_value)
            self._service = await NacosAIService.create_ai_service(builder.build())
        except NacosRegistrationError:
            raise
        except Exception as exc:  # noqa: BLE001 - map SDK failures to a stable category
            raise _classify(exc) from exc
        return self._service

    async def get_mcp_server(self, name: str, version: str) -> ServerDefinition | None:
        service = await self._ai()
        try:
            from v2.nacos.ai.nacos_ai_service import GetMcpServerParam

            detail = await service.get_mcp_server(GetMcpServerParam(mcp_name=name, version=version))
        except Exception as exc:  # noqa: BLE001
            if _is_not_found(exc):
                return None
            raise _classify(exc) from exc
        if detail is None:
            return None
        tool_spec = _value(detail, "toolSpec", "tool_spec")
        raw_tools = _value(tool_spec, "tools", default=[]) or []
        tools = tuple(
            ToolSpec(
                name=str(_value(tool, "name", default="")),
                description=str(_value(tool, "description", default="") or ""),
                input_schema=dict(_value(tool, "inputSchema", "input_schema", default={}) or {}),
            )
            for tool in raw_tools
        )
        raw_endpoints = _value(detail, "backendEndpoints", "backend_endpoints", default=[]) or []
        endpoints = tuple(
            Endpoint(
                address=str(_value(endpoint, "address", "ip", default="")),
                port=int(_value(endpoint, "port", default=0) or 0),
            )
            for endpoint in raw_endpoints
        )
        return ServerDefinition(
            version=str(_value(detail, "version", default=version)),
            protocol=str(_value(detail, "protocol", default=PROTOCOL)),
            tools=tools,
            endpoints=endpoints,
        )

    async def release_mcp_server(
        self, name: str, version: str, description: str, tools: Sequence[ToolSpec]
    ) -> None:
        service = await self._ai()
        try:
            from v2.nacos.ai.nacos_ai_service import ReleaseMcpServerParam
            from v2.nacos.ai.model.mcp.mcp import (
                McpServerBasicInfo,
                McpToolSpecification,
                ServerVersionDetail,
            )

            server_spec = McpServerBasicInfo(
                name=name,
                description=description,
                protocol=PROTOCOL,
                versionDetail=ServerVersionDetail(version=version),
            )
            tool_spec = McpToolSpecification(
                tools=[
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "inputSchema": dict(tool.input_schema),
                    }
                    for tool in tools
                ]
            )
            await service.release_mcp_server(
                ReleaseMcpServerParam(server_spec=server_spec, tool_spec=tool_spec)
            )
        except Exception as exc:  # noqa: BLE001
            raise _classify(exc) from exc

    async def register_endpoint(self, name: str, version: str, address: str, port: int) -> None:
        service = await self._ai()
        try:
            from v2.nacos.ai.nacos_ai_service import RegisterMcpServerEndpointParam

            await service.register_mcp_server_endpoint(
                RegisterMcpServerEndpointParam(
                    mcp_name=name, address=address, port=port, version=version
                )
            )
        except Exception as exc:  # noqa: BLE001
            raise _classify(exc) from exc

    async def shutdown(self) -> None:
        service, self._service = self._service, None
        if service is None:
            return
        try:
            await service.shutdown()
        except Exception as exc:  # noqa: BLE001 - shutdown must never mask the original failure
            logger.warning("Nacos AI client shutdown failed: %s", type(exc).__name__)


def build_nacos_client(settings: Settings) -> NacosAiClient:
    return SdkNacosAiClient(settings)
