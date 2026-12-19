import pytest
from pydantic import ValidationError

from app.core.config import Settings, load_settings
from app.modules.registry import MODULES


def test_single_program_defaults():
    settings = Settings()
    assert settings.server_port == 18082
    assert settings.nacos_endpoint_port == 18082
    assert settings.nacos_enabled is False


@pytest.mark.parametrize("environment", ["dev", "qa", "staging"])
def test_unsupported_environments(environment):
    with pytest.raises(ValidationError):
        Settings(app_env=environment)


@pytest.mark.parametrize(
    "fields",
    [{"app_env": "production"}, {"app_env": "test"}, {"server_host": "0.0.0.0"}],
)
def test_exposed_listener_requires_token(fields):
    with pytest.raises(ValidationError, match="BEARER_TOKEN"):
        Settings(**fields)


def test_environment_overrides_selected_file(tmp_path, monkeypatch):
    import app.core.config as config

    monkeypatch.setattr(config, "SERVICE_ROOT", tmp_path)
    (tmp_path / ".env.production").write_text(
        "APP_ENV=production\nSECURITY_BEARER_TOKEN=test-token\nSERVER_PORT=19000\n"
        "NACOS_TIMEOUT_SECONDS=120\nNACOS_ENABLED=false\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SERVER_PORT", "19001")
    settings = load_settings()
    assert settings.server_port == 19001
    assert settings.nacos_timeout_seconds == 120
    assert "test-token" not in repr(settings)


def test_local_override_file_wins_over_the_standard_template(tmp_path, monkeypatch):
    import app.core.config as config

    monkeypatch.setattr(config, "SERVICE_ROOT", tmp_path)
    (tmp_path / ".env.production").write_text(
        "APP_ENV=production\nSECURITY_BEARER_TOKEN=base-token\nSERVER_PORT=19000\n",
        encoding="utf-8",
    )
    (tmp_path / ".env.production.local").write_text(
        "SERVER_PORT=19100\nNACOS_TIMEOUT_SECONDS=7\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("APP_ENV", "production")
    settings = load_settings()
    assert settings.server_port == 19100
    assert settings.nacos_timeout_seconds == 7
    assert settings.bearer_token_value == "base-token"


def test_environment_templates_cover_all_settings():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    expected = {name.upper() for name in Settings.model_fields}
    for module in MODULES:
        fields = {name.upper() for name in module.config.model_fields}
        assert not fields.intersection(expected)
        expected.update(fields)
    for environment in ("local", "test", "production"):
        path = root / f".env.{environment}"
        lines = path.read_text(encoding="utf-8").splitlines()
        actual = set()
        for index, line in enumerate(lines):
            if line and not line.startswith("#"):
                key = line.split("=", 1)[0]
                assert key not in actual
                actual.add(key)
                assert index > 0 and lines[index - 1].startswith("#")
        assert actual == expected
        parsed = Settings(_env_file=path, security_bearer_token="template-test-token")
        assert parsed.app_env == environment
        for module in MODULES:
            module.config(_env_file=path)


def test_registered_endpoint_must_be_allowed_by_the_transport():
    with pytest.raises(ValidationError, match="MCP_ALLOWED_HOSTS"):
        Settings(
            security_bearer_token="t",
            nacos_enabled=True,
            nacos_public_host="10.0.0.20",
        )


def test_registered_endpoint_port_follows_the_listening_port():
    settings = Settings(
        security_bearer_token="t",
        nacos_enabled=True,
        nacos_public_host="10.0.0.20",
        mcp_allowed_hosts=["127.0.0.1:*", "10.0.0.20:*"],
    )
    assert settings.nacos_endpoint_port == settings.server_port
    explicit = settings.model_copy(update={"nacos_public_port": 30080})
    assert explicit.nacos_endpoint_port == 30080


def test_service_identity_can_be_overridden_without_renaming_project(monkeypatch):
    monkeypatch.setenv("APP_SERVICE_NAME", "2-warehouse.mcp")
    monkeypatch.setenv("APP_SERVICE_VERSION", "1.2.4")
    monkeypatch.delenv("OBSERVABILITY_METRICS_NAMESPACE", raising=False)
    settings = load_settings()
    assert settings.app_service_name == "2-warehouse.mcp"
    assert settings.app_service_version == "1.2.4"
    assert settings.observability_metrics_namespace == "_2_warehouse_mcp"


def test_default_identity_follows_project_metadata(monkeypatch):
    import tomllib
    from pathlib import Path

    for key in ("APP_SERVICE_NAME", "APP_SERVICE_VERSION", "OBSERVABILITY_METRICS_NAMESPACE"):
        monkeypatch.delenv(key, raising=False)
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    settings = Settings()
    assert settings.app_service_name == project["name"]
    assert settings.app_service_version == project["version"]
