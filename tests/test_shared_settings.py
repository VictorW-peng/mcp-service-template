from pathlib import Path

import pytest
from pydantic import SecretStr

from app.core.application import create_app
from app.core.config import Settings
from app.core.modules import configuration_keys
from app.extensions import BusinessApp, ModuleDefinition, ModuleSettings, ToolMetadata


class SharedSettings(ModuleSettings):
    region: str = "default"
    token: SecretStr | None = None


def _tool(tools, context):
    @tools.tool(metadata=ToolMetadata(read_only=True))
    def ping() -> str:
        """Return a static value."""
        return "pong"

    return ping


def _module(name="sample"):
    return ModuleDefinition(name, _tool)


def test_configuration_keys_include_shared_fields_and_reject_aliases():
    business = BusinessApp((_module(),), shared_settings_type=SharedSettings)
    keys = configuration_keys(business)
    assert "SHARED_REGION" in keys and "SHARED_TOKEN" in keys
    assert "SAMPLE_MAX_ITEMS" not in keys

    from pydantic import Field

    class Aliased(ModuleSettings):
        token: str = Field(validation_alias="OTHER_TOKEN")

    with pytest.raises(ValueError, match="SHARED_TOKEN"):
        configuration_keys(BusinessApp(shared_settings_type=Aliased))


def test_shared_settings_are_loaded_with_shared_prefix_and_injected(tmp_path, monkeypatch):
    import app.core.config as config

    monkeypatch.setattr(config, "SERVICE_ROOT", tmp_path)
    (tmp_path / ".env.test").write_text(
        "SHARED_REGION=from-file\nSHARED_TOKEN=file-secret\n", encoding="utf-8"
    )
    (tmp_path / ".env.test.local").write_text(
        "SHARED_REGION=from-local\n", encoding="utf-8"
    )
    calls = []

    def register(registry, settings):
        calls.append((registry, settings))

    app = create_app(
        Settings(app_env="test", observability_metrics_token="scrape", security_bearer_token="test-token"),
        business=BusinessApp(
            (_module(),), register_shared_resources=register, shared_settings_type=SharedSettings
        ),
    )
    assert len(calls) == 1
    registry, settings = calls[0]
    assert registry.environment == "test"
    assert registry.execution is app.state.execution_policy
    assert settings.region == "from-local"
    assert settings.token.get_secret_value() == "file-secret"
    assert "file-secret" not in repr(settings)


def test_shared_callback_with_optional_second_parameter_is_not_guessed(monkeypatch):
    calls = []

    def register(resources, optional=None):
        calls.append(optional)

    create_app(
        Settings(),
        business=BusinessApp((_module(),), register_shared_resources=register),
    )
    assert calls == [None]


def test_shared_callback_rejects_non_model_declaration():
    with pytest.raises(ValueError, match="shared_settings_type"):
        configuration_keys(BusinessApp(shared_settings_type=object))


def test_module_text_does_not_reference_equipment_or_user_business():
    assert not Path("src/app/core").joinpath("modules.py").read_text().find("equipment") >= 0
