import pytest
from pydantic import ValidationError

from app.core.config import Settings, load_settings
from app.core.modules import configuration_keys
from app.modules import application
from app.core.environment import FRAMEWORK_KEYS, standard_files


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
    monkeypatch.setenv("OBSERVABILITY_METRICS_TOKEN", "scrape")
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
    monkeypatch.setenv("OBSERVABILITY_METRICS_TOKEN", "scrape")
    settings = load_settings()
    assert settings.server_port == 19100
    assert settings.nacos_timeout_seconds == 7
    assert settings.bearer_token_value == "base-token"


def test_environment_templates_cover_all_settings():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert FRAMEWORK_KEYS == {field.upper() for field in Settings.model_fields}
    for file in standard_files(root, configuration_keys(application)):
        environment, path = file.environment, file.path
        parsed = Settings(_env_file=path, observability_metrics_token="scrape", security_bearer_token="template-test-token")
        assert parsed.app_env == environment
        for module in application.modules:
            if module.settings_type:
                module.settings_type(_env_file=path, _env_prefix=module.name.upper() + "_")


@pytest.mark.parametrize("replacement", ["", "# 无单位", "SERVER_PORT=42", "SERVER_PORT=SECRET"])
def test_config_errors_are_safe_and_locatable(tmp_path, replacement):
    from pathlib import Path
    from shutil import copyfile

    root = Path(__file__).resolve().parents[1]
    for env in ("local", "test", "production"):
        copyfile(root / f".env.{env}", tmp_path / f".env.{env}")
    file = tmp_path / ".env.test"
    lines = file.read_text(encoding="utf-8").splitlines()
    index = next(i for i, text in enumerate(lines) if text.startswith("SERVER_PORT="))
    if replacement:
        lines[index - 1] = replacement
    else:
        del lines[index]
    file.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError, match="SERVER_PORT") as error:
        standard_files(tmp_path, configuration_keys(application))
    assert "SECRET" not in str(error.value)


@pytest.mark.parametrize("environment", ["local", "test", "production"])
def test_duplicate_environment_key_is_rejected(tmp_path, environment):
    from pathlib import Path
    from shutil import copyfile

    root = Path(__file__).resolve().parents[1]
    for name in ("local", "test", "production"):
        copyfile(root / f".env.{name}", tmp_path / f".env.{name}")
    path = tmp_path / f".env.{environment}"
    lines = path.read_text(encoding="utf-8").splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith("SERVER_PORT="))
    lines.insert(index + 1, "SERVER_PORT=19000")
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate SERVER_PORT") as error:
        standard_files(tmp_path, configuration_keys(application))
    assert str(error.value) == f".env.{environment}: duplicate SERVER_PORT"


def test_file_environment_must_match_even_with_process_override(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.config.SERVICE_ROOT", tmp_path)
    monkeypatch.setenv("APP_ENV", "local")
    (tmp_path / ".env.local").write_text("APP_ENV=test")
    with pytest.raises(ValueError, match="APP_ENV"):
        load_settings()


def test_service_identity_can_be_overridden_without_renaming_project(monkeypatch):
    monkeypatch.setenv("APP_SERVICE_NAME", "2-warehouse.mcp")
    monkeypatch.setenv("APP_SERVICE_VERSION", "1.2.4")
    monkeypatch.delenv("OBSERVABILITY_METRICS_NAMESPACE", raising=False)
    settings = Settings()
    assert settings.app_service_name == "2-warehouse.mcp"
    assert settings.app_service_version == "1.2.4"
    assert settings.observability_metrics_namespace == "_2_warehouse_mcp"


def test_default_identity_follows_project_metadata(monkeypatch):
    import json
    import tomllib
    from pathlib import Path

    for key in ("APP_SERVICE_NAME", "APP_SERVICE_VERSION", "OBSERVABILITY_METRICS_NAMESPACE"):
        monkeypatch.delenv(key, raising=False)
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if (root / "application.json").exists():
        project = json.loads((root / "application.json").read_bytes())
    settings = Settings()
    assert settings.app_service_name == project["name"]
    assert settings.app_service_version == project["version"]


def test_standard_environments_disable_registration():
    from pathlib import Path
    from app.core.environment import standard_files

    for file in standard_files(Path(__file__).resolve().parents[1]):
        assert file.values["NACOS_ENABLED"] == file.values["NACOS_REQUIRED"] == "false"
