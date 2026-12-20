import secrets
import pytest
from fastapi.testclient import TestClient

from app.core.application import create_app
from app.core.config import Settings
import app.modules.equipment.resources as equipment_resources

SOURCES = ("http", "async_sdk", "sync_sdk", "query")


def local_settings(**overrides):
    values = {"mcp_delegation_secret":secrets.token_hex(32), "security_bearer_token": "protocol-test-token", "nacos_enabled": False}
    values.update(overrides)
    return Settings(**values)


def enable_local_source(monkeypatch, source):
    monkeypatch.setenv("EQUIPMENT_SOURCE", source)
    monkeypatch.setenv(
        "EQUIPMENT_HTTP_MOCK_ENABLED", "true" if source == "http" else "false"
    )


@pytest.mark.parametrize("source", SOURCES)
def test_each_local_source_starts_the_single_equipment_gateway(source, monkeypatch):
    enable_local_source(monkeypatch, source)
    app = create_app(local_settings())
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 200
        payload = response.json()
        assert payload["modules"] == ["equipment"]
        assert payload["capabilities"] == {
            "equipment.operations":"ready",
            "equipment.gateway": "ready",
            "nacos": "disabled",
        }
        assert app.state.resources.get("equipment.gateway") is not None


@pytest.mark.parametrize("source", SOURCES)
def test_unselected_adapter_classes_are_not_constructed(source, monkeypatch):
    enable_local_source(monkeypatch, source)
    selected = {
        "http": "HttpEquipmentGateway",
        "async_sdk": "AsyncSdkEquipmentGateway",
        "sync_sdk": "SyncSdkEquipmentGateway",
        "query": "QueryEquipmentGateway",
    }[source]
    names = (
        "HttpEquipmentGateway",
        "AsyncSdkEquipmentGateway",
        "SyncSdkEquipmentGateway",
        "QueryEquipmentGateway",
    )
    for name in names:
        if name != selected:
            monkeypatch.setattr(
                equipment_resources,
                name,
                lambda *args, _name=name, **kwargs: (_ for _ in ()).throw(
                    AssertionError(f"constructed {_name}")
                ),
            )
    app = create_app(local_settings())
    with TestClient(app):
        assert app.state.resources.statuses()["equipment.gateway"] == "ready"


def test_local_http_without_mock_requires_base_url_and_token(monkeypatch):
    monkeypatch.setenv("EQUIPMENT_SOURCE", "http")
    monkeypatch.setenv("EQUIPMENT_HTTP_MOCK_ENABLED", "false")
    with pytest.raises(ValueError, match="EQUIPMENT_BASE_URL"):
        create_app(local_settings())
    monkeypatch.setenv("EQUIPMENT_BASE_URL", "https://api.example.test")
    with pytest.raises(ValueError, match="EQUIPMENT_API_TOKEN"):
        create_app(local_settings())
    monkeypatch.setenv("EQUIPMENT_API_TOKEN", "private-token")
    with pytest.raises(ValueError, match="local mock"):
        create_app(local_settings())


@pytest.mark.parametrize("environment", ["test", "production"])
@pytest.mark.parametrize("source", SOURCES)
def test_simulated_sources_are_rejected_outside_local(environment, source, monkeypatch):
    monkeypatch.setenv("EQUIPMENT_SOURCE", source)
    monkeypatch.setenv("EQUIPMENT_HTTP_MOCK_ENABLED", "true")
    settings = Settings(
        app_env=environment,
        security_bearer_token="test-token",
        observability_metrics_token="test-metrics",
        nacos_enabled=False,
        nacos_required=False,
    )
    with pytest.raises(ValueError, match="EQUIPMENT_"):
        create_app(settings)


def test_non_local_http_requires_configuration_and_never_falls_back(monkeypatch):
    monkeypatch.setenv("EQUIPMENT_SOURCE", "http")
    monkeypatch.setenv("EQUIPMENT_HTTP_MOCK_ENABLED", "false")
    settings = Settings(
        app_env="test",
        security_bearer_token="test-token",
        observability_metrics_token="test-metrics",
        nacos_enabled=False,
        nacos_required=False,
    )
    with pytest.raises(ValueError, match="EQUIPMENT_BASE_URL"):
        create_app(settings)
    monkeypatch.setenv("EQUIPMENT_BASE_URL", "https://api.example.test")
    monkeypatch.setenv("EQUIPMENT_API_TOKEN", "token")
    with pytest.raises(ValueError, match="local mock"):
        create_app(settings)


def test_invalid_base_url_with_credentials_is_rejected_without_echo(monkeypatch):
    monkeypatch.setenv("EQUIPMENT_SOURCE", "http")
    monkeypatch.setenv("EQUIPMENT_HTTP_MOCK_ENABLED", "false")
    monkeypatch.setenv("EQUIPMENT_BASE_URL", "https://user:secret@api.example.test")
    monkeypatch.setenv("EQUIPMENT_API_TOKEN", "token")
    with pytest.raises(ValueError, match="credentials") as error:
        create_app(local_settings())
    assert "secret" not in str(error.value)


def test_equipment_timeout_and_limit_override_the_public_policy(monkeypatch):
    from app.core.config import read_settings
    from app.modules.equipment.config import EquipmentSettings

    enable_local_source(monkeypatch, "http")
    monkeypatch.setenv("EQUIPMENT_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("EQUIPMENT_MAX_ROWS", "2")
    app = create_app(local_settings())
    assert app.state.execution_policy.timeout_seconds == 10
    settings = read_settings(EquipmentSettings, "local", "EQUIPMENT_")
    effective = equipment_resources.effective_policy(app.state.execution_policy, settings)
    assert effective.timeout_seconds == 5
    assert effective.query_max_rows == 2
    assert app.state.execution_policy.query_max_rows == 100


def test_invalid_equipment_overrides_fail_assembly(monkeypatch):
    enable_local_source(monkeypatch, "http")
    monkeypatch.setenv("EQUIPMENT_TIMEOUT_SECONDS", "61")
    with pytest.raises(ValueError, match="EQUIPMENT_TIMEOUT_SECONDS"):
        create_app(local_settings())
    monkeypatch.setenv("EQUIPMENT_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("EQUIPMENT_MAX_ROWS", "1001")
    with pytest.raises(ValueError, match="EQUIPMENT_MAX_ROWS"):
        create_app(local_settings())
