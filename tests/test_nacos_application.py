import pytest
from fastapi.testclient import TestClient

from app.core.application import create_app
from app.core.config import Settings
from app.core.nacos.errors import NacosUnavailableError
from app.core.resources import AppResources
from app.extensions import BusinessApp

NACOS = {
    "nacos_enabled": True,
    "nacos_server_addr": "10.0.0.10:8848",
    "nacos_username": "registrar",
    "nacos_password": "secret",
    "nacos_public_host": "10.0.0.20",
    "nacos_public_port": 18082,
    "mcp_allowed_hosts": ["127.0.0.1:*", "10.0.0.20:18082"],
}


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


def settings(**overrides):
    values = {"security_bearer_token": "protocol-test-token"}
    values.update(NACOS)
    values.update(overrides)
    return Settings.model_validate(values)


def test_failed_registration_marks_readiness_unhealthy():
    app = create_app(
        settings(),
        resources=AppResources(),
        business=BusinessApp(),
        nacos_client_factory=lambda _: FailingClient(),
    )
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 503
        assert response.json()["capabilities"]["nacos"] == "error"
        assert "unreachable" not in response.text


def test_required_registration_failure_stops_startup():
    app = create_app(
        settings(nacos_required=True),
        resources=AppResources(),
        business=BusinessApp(),
        nacos_client_factory=lambda _: FailingClient(),
    )
    with pytest.raises(RuntimeError):
        with TestClient(app):
            pass


def test_disabled_registration_is_reported_as_disabled():
    app = create_app(
        Settings(security_bearer_token="protocol-test-token", nacos_enabled=False),
        resources=AppResources(),
        business=BusinessApp(),
    )
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 200
        assert response.json()["capabilities"]["nacos"] == "disabled"
