import pytest
from fastapi.testclient import TestClient

from app.clients import ApplicationClients
from app.core.application import create_app
from app.core.config import NacosSettings, Settings
from app.core.nacos.errors import NacosUnavailableError
from app.core.resources import AppResources


class FakeFiles:
    async def start(self):
        pass

    async def close(self):
        pass


class FakeMinio:
    async def start(self):
        pass

    async def close(self):
        pass


class FailingClient:
    def __init__(self):
        self.shutdowns = 0

    async def get_mcp_server(self, name, version):
        raise NacosUnavailableError("nacos is unreachable")

    async def release_mcp_server(self, name, version, description, tools):
        raise AssertionError("release must not be called")

    async def register_endpoint(self, name, version, address, port):
        raise AssertionError("endpoint must not be registered")

    async def shutdown(self):
        self.shutdowns += 1


def fake_clients():
    resources = AppResources()
    dify, minio = FakeFiles(), FakeMinio()
    for name, client in (("dify_files", dify), ("minio", minio)):
        resources.register(name, enabled=True, start=client.start, close=client.close, value=client)
    return ApplicationClients(resources, dify, minio)


def settings(**overrides):
    values = {"security": {"bearer_token": "protocol-test-token"}}
    values.update(overrides)
    return Settings(**values)


def nacos_settings(**overrides):
    values = {
        "enabled": True,
        "server_addr": "10.0.0.10:8848",
        "username": "registrar",
        "password": "secret",
        "public_host": "10.0.0.20",
        "public_port": 18082,
    }
    values.update(overrides)
    return NacosSettings(**values)


def test_failed_registration_marks_readiness_unhealthy():
    clients = fake_clients()
    app = create_app(
        settings(nacos=nacos_settings()),
        clients=clients,
        nacos_client_factory=lambda _: FailingClient(),
    )
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 503
        assert response.json()["capabilities"]["nacos"] == "error"
        assert "unreachable" not in response.text


def test_required_registration_failure_stops_startup():
    clients = fake_clients()
    app = create_app(
        settings(nacos=nacos_settings(required=True)),
        clients=clients,
        nacos_client_factory=lambda _: FailingClient(),
    )
    with pytest.raises(RuntimeError):
        with TestClient(app):
            pass


def test_disabled_registration_is_reported_as_disabled():
    app = create_app(settings(), clients=fake_clients())
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 200
        assert response.json()["capabilities"]["nacos"] == "disabled"
