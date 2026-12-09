import asyncio

import pytest

from app.core.config import Settings
from app.core.nacos.contract import ServerDefinition, ToolSpec
from app.core.nacos.errors import NacosConfigError, NacosConflictError
from app.core.nacos.registry import NacosRegistry

TOOL = ToolSpec(
    name="add",
    description="add two integers",
    input_schema={
        "type": "object",
        "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
        "required": ["a", "b"],
    },
)


def settings(**overrides):
    values = {
        "nacos_enabled": True,
        "nacos_server_addr": "10.0.0.10:8848",
        "nacos_username": "registrar",
        "nacos_password": "secret",
        "nacos_public_host": "10.0.0.20",
        "nacos_public_port": 18082,
        "mcp_allowed_hosts": ["127.0.0.1:*", "10.0.0.20:18082"],
    }
    values.update(overrides)
    return Settings(**values)


class FakeClient:
    def __init__(self, existing=None):
        self.existing = existing
        self.released = []
        self.endpoints = []
        self.shutdowns = 0

    async def get_mcp_server(self, name, version):
        return self.existing

    async def release_mcp_server(self, name, version, description, tools):
        self.released.append((name, version, tuple(tools)))

    async def register_endpoint(self, name, version, address, port):
        self.endpoints.append((name, version, address, port))

    async def shutdown(self):
        self.shutdowns += 1


async def tools():
    return (TOOL,)


def registry(client, **overrides):
    return NacosRegistry(
        settings=settings(**overrides),
        service_name="demo-tools",
        service_version="1.0.0",
        description="demo tools",
        tool_provider=tools,
        client_factory=lambda _: client,
    )


def test_new_version_is_released_and_endpoint_registered():
    client = FakeClient()
    asyncio.run(registry(client).start())
    assert client.released == [("demo-tools", "1.0.0", (TOOL,))]
    assert client.endpoints == [("demo-tools", "1.0.0", "10.0.0.20", 18082)]


def test_same_contract_restart_skips_release_but_registers_endpoint():
    existing = ServerDefinition("1.0.0", "streamable-http", (TOOL,))
    client = FakeClient(existing)
    asyncio.run(registry(client).start())
    assert client.released == []
    assert client.endpoints == [("demo-tools", "1.0.0", "10.0.0.20", 18082)]


def test_conflicting_contract_fails_without_registering_endpoint():
    changed = ToolSpec(
        name="add",
        description="add",
        input_schema={"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]},
    )
    existing = ServerDefinition("1.0.0", "streamable-http", (changed,))
    client = FakeClient(existing)
    with pytest.raises(NacosConflictError) as error:
        asyncio.run(registry(client).start())
    assert "1.0.0" in str(error.value)
    assert client.endpoints == []
    assert client.shutdowns == 1


def test_incomplete_configuration_fails_before_client_creation():
    created = []
    instance = NacosRegistry(
        settings=Settings(nacos_enabled=True),
        service_name="demo-tools",
        service_version="1.0.0",
        description="demo tools",
        tool_provider=tools,
        client_factory=lambda _: created.append(True),
    )
    with pytest.raises(NacosConfigError) as error:
        asyncio.run(instance.start())
    assert "NACOS_SERVER_ADDR" in str(error.value)
    assert created == []


def test_disabled_registry_does_nothing():
    client = FakeClient()
    asyncio.run(registry(client, nacos_enabled=False).start())
    assert client.released == []
    assert client.endpoints == []
