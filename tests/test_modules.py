import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.application import create_app
from app.core.config import ModuleSettings, Settings
from app.core.modules import Module


def first(mcp, config, resources):
    @mcp.tool()
    def lookup() -> str:
        return "first"


def second(mcp, config, resources):
    @mcp.tool(name="lookup")
    def other_name() -> str:
        return "second"


@pytest.mark.parametrize("name, message", [("alpha", "module.*alpha"), ("beta", "tool.*lookup")])
def test_duplicate_registration_fails_before_serving(name, message):
    with pytest.raises(ValueError, match=message):
        create_app(Settings(), modules=(Module("alpha", first), Module(name, second)))


def test_removing_a_module_keeps_the_other_available():
    app = create_app(Settings(), modules=(Module("beta", second),))
    with TestClient(app) as client:
        assert client.get("/health/readiness").json()["modules"] == ["beta"]
        assert [t.name for t in asyncio.run(app.state.mcp.list_tools())] == ["lookup"]


def test_module_cannot_shadow_service_configuration():
    class BadSettings(ModuleSettings):
        server_port: int = 42

    with pytest.raises(ValueError, match="duplicate setting: SERVER_PORT"):
        create_app(Settings(), modules=(Module("bad", first, BadSettings),))


def test_module_settings_follow_selected_environment_and_local_overrides(tmp_path, monkeypatch):
    import app.core.config as config

    class PartsSettings(ModuleSettings):
        parts_limit: int = 10

    values = []

    def capture(mcp, settings, resources):
        values.append(settings.parts_limit)

    monkeypatch.setattr(config, "SERVICE_ROOT", tmp_path)
    monkeypatch.delenv("PARTS_LIMIT", raising=False)
    modules = (Module("parts", capture, PartsSettings),)
    settings = Settings(app_env="test", security_bearer_token="test-token")
    (tmp_path / ".env.test").write_text("PARTS_LIMIT=20")
    create_app(settings, modules=modules)
    (tmp_path / ".env.test.local").write_text("PARTS_LIMIT=30")
    create_app(settings, modules=modules)
    monkeypatch.setenv("PARTS_LIMIT", "40")
    create_app(settings, modules=modules)
    assert values == [20, 30, 40]
