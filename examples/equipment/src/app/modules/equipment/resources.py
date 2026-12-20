"""Environment validation and selection of exactly one equipment gateway."""

from __future__ import annotations

from urllib.parse import urlsplit

from app.extensions import (
    CallRunner,
    ExecutionPolicy,
    HttpClient,
    ResourceRegistry,
)

from .adapters.async_sdk import AsyncSdkEquipmentGateway
from .adapters.http import HttpEquipmentGateway
from .adapters.query import QueryEquipmentGateway
from .adapters.sync_sdk import SyncSdkEquipmentGateway
from .config import EquipmentSettings
from .operations import Operations
from .gateway import EquipmentGateway
from .mock.sdk import AsyncEquipmentSDK, QueryEquipmentSource, SyncEquipmentSDK
from .mock.transport import build_mock_transport

RESOURCE_NAME = "equipment.gateway"


def effective_policy(base: ExecutionPolicy, settings: EquipmentSettings) -> ExecutionPolicy:
    return base.with_overrides(
        timeout_seconds=settings.timeout_seconds,
        query_max_rows=settings.max_rows,
    )


def _validated_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("EQUIPMENT_BASE_URL must be an absolute HTTP(S) URL")
    if parsed.username or parsed.password:
        raise ValueError("EQUIPMENT_BASE_URL must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("EQUIPMENT_BASE_URL must not contain a query or fragment")
    try:
        parsed.port
    except ValueError:
        raise ValueError("EQUIPMENT_BASE_URL has an invalid port") from None
    return value


def validate_configuration(settings: EquipmentSettings, environment: str) -> None:
    """Reject environment and required-value errors before any adapter is built."""
    if environment not in {"local", "test", "production"}:
        raise ValueError("APP_ENV must be local, test or production")
    if settings.source == "http":
        if settings.http_mock_enabled:
            if environment != "local":
                raise ValueError(
                    "EQUIPMENT_HTTP_MOCK_ENABLED is only allowed when APP_ENV=local"
                )
            if settings.base_url:
                _validated_base_url(settings.base_url)
            return
        if not settings.base_url:
            raise ValueError("EQUIPMENT_BASE_URL is required when the HTTP mock is disabled")
        _validated_base_url(settings.base_url)
        if settings.api_token_value is None:
            raise ValueError("EQUIPMENT_API_TOKEN is required when the HTTP mock is disabled")
        return
    if environment != "local":
        raise ValueError(
            f"EQUIPMENT_SOURCE={settings.source} is a simulated source; "
            "it is only allowed when APP_ENV=local"
        )


def build_gateway(
    settings: EquipmentSettings, policy: ExecutionPolicy, environment: str
) -> EquipmentGateway:
    validate_configuration(settings, environment)
    if settings.source == "http":
        headers = {}
        if settings.api_token_value is not None:
            headers["Authorization"] = f"Bearer {settings.api_token_value}"
        base_url = settings.base_url or "http://equipment.mock"
        transport = build_mock_transport() if settings.http_mock_enabled else None
        client = HttpClient(
            base_url,
            policy=policy,
            headers=headers,
            transport=transport,
            name="equipment.http",
        )
        return HttpEquipmentGateway(client)
    if settings.source == "async_sdk":
        runner = CallRunner(policy, name="equipment.async_sdk")
        return AsyncSdkEquipmentGateway(AsyncEquipmentSDK(), runner)
    if settings.source == "sync_sdk":
        runner = CallRunner(policy, name="equipment.sync_sdk")
        return SyncSdkEquipmentGateway(SyncEquipmentSDK(), runner)
    runner = CallRunner(policy, name="equipment.query")
    return QueryEquipmentGateway(QueryEquipmentSource(), runner)


def register_resources(registry: ResourceRegistry, settings: EquipmentSettings) -> None:
    validate_configuration(settings, registry.environment)
    if registry.environment != "local" or (settings.source == "http" and not settings.http_mock_enabled):
        raise ValueError("EQUIPMENT_SOURCE requires local mock access, writes and receipts")
    registry.register("equipment.operations", factory=Operations, required=True)
    policy = effective_policy(registry.execution, settings)

    def factory():
        return build_gateway(settings, policy, registry.environment)

    registry.register(RESOURCE_NAME, factory=factory, required=True)
