import pytest
from fastapi.testclient import TestClient

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import (
    BusinessApp,
    DuplicateModuleError,
    DuplicateToolError,
    ModuleDefinition,
    ModuleSettings,
    ToolMetadata,
)


def first(tools, context):
    @tools.tool(metadata=ToolMetadata(read_only=True))
    def lookup() -> str:
        """Return the first value."""
        return "first"


def second(tools, context):
    @tools.tool(name="lookup", metadata=ToolMetadata(read_only=True))
    def other_name() -> str:
        """Return the second value."""
        return "second"


def test_duplicate_module_fails_before_registration():
    module = ModuleDefinition("alpha", lambda *_: pytest.fail("premature registration"))
    with pytest.raises(DuplicateModuleError, match="module.*alpha"):
        create_app(Settings(), business=BusinessApp((module, module)))


@pytest.mark.parametrize("same_module", [True, False])
def test_duplicate_public_name_reports_both_owners(same_module):
    def both(tools, context):
        first(tools, context)
        second(tools, context)

    modules = (
        (ModuleDefinition("alpha", both),)
        if same_module
        else (ModuleDefinition("alpha", first), ModuleDefinition("beta", second))
    )
    with pytest.raises(
        DuplicateToolError, match="tool.*lookup.*alpha.*" + ("alpha" if same_module else "beta")
    ):
        create_app(Settings(), business=BusinessApp(modules))


@pytest.mark.asyncio
async def test_removing_a_module_keeps_the_other_available(mcp_client):
    app = create_app(Settings(), business=BusinessApp((ModuleDefinition("beta", second),)))
    async with mcp_client(app) as session:
        assert [t.name for t in (await session.list_tools()).tools] == ["lookup"]
        assert (await session.call_tool("lookup", {})).content[0].text == "second"


@pytest.mark.parametrize("name", ["server", "app_aux", "shared", "mcp", "bad_", "A"])
def test_reserved_or_invalid_module_name(name):
    with pytest.raises(ValueError, match="module"):
        create_app(Settings(), business=BusinessApp((ModuleDefinition(name, first),)))


def test_prefix_collision_reports_both_fields():
    class A(ModuleSettings):
        b_c: int = 1

    class AB(ModuleSettings):
        c: int = 2

    with pytest.raises(ValueError, match=r"A_B_C.*a\.b_c.*a_b\.c"):
        create_app(
            Settings(),
            business=BusinessApp(
                (
                    ModuleDefinition("a", first, A),
                    ModuleDefinition("a_b", second, AB),
                )
            ),
        )


@pytest.mark.parametrize("environment", ["local", "test", "production"])
def test_module_settings_follow_selected_environment_and_local_overrides(
    tmp_path, monkeypatch, environment
):
    import app.core.config as config

    class PartsSettings(ModuleSettings):
        limit: int = 10

    values = []

    def capture(tools, context):
        values.append(context.settings.limit)
        first(tools, context)

    monkeypatch.setattr(config, "SERVICE_ROOT", tmp_path)
    monkeypatch.delenv("PARTS_LIMIT", raising=False)
    business = BusinessApp((ModuleDefinition("parts", capture, PartsSettings),))
    settings = Settings(app_env=environment, observability_metrics_token="scrape", security_bearer_token="test-token")
    create_app(settings, business=business)
    (tmp_path / f".env.{environment}").write_text("PARTS_LIMIT=20")
    create_app(settings, business=business)
    (tmp_path / f".env.{environment}.local").write_text("PARTS_LIMIT=30")
    create_app(settings, business=business)
    monkeypatch.setenv("PARTS_LIMIT", "40")
    create_app(settings, business=business)
    assert values == [10, 20, 30, 40]
    monkeypatch.setenv("PARTS_LIMIT", "sensitive-detail")
    with pytest.raises(ValueError, match="PARTS_LIMIT") as failure:
        create_app(settings, business=business)
    assert "sensitive-detail" not in str(failure.value)


@pytest.mark.parametrize("environment", ["test", "production"])
def test_zero_registered_tools_rejected_outside_local(environment):
    with pytest.raises(ValueError, match="no tools"):
        create_app(
            Settings(app_env=environment, observability_metrics_token="scrape", security_bearer_token="temporary"),
            business=BusinessApp((ModuleDefinition("empty", lambda *_: None),)),
        )


@pytest.mark.asyncio
async def test_empty_local_service_is_ready_and_never_registers(mcp_client):
    app = create_app(
        Settings(nacos_enabled=False, nacos_required=False),
        business=BusinessApp(),
        nacos_client_factory=lambda _: pytest.fail("Nacos accessed"),
    )
    with TestClient(app) as client:
        response = client.get("/health/readiness")
        assert response.status_code == 200 and response.json()["modules"] == []
    async with mcp_client(create_app(Settings(), business=BusinessApp())) as session:
        assert (await session.list_tools()).tools == []


@pytest.mark.parametrize("reference", ["alpha.http", "shared.http", "beta.missing"])
def test_resource_scope_is_checked_before_start(reference):
    def private(registry, config):
        registry.register("alpha.http", factory=lambda: pytest.fail("opened"), required=True)

    def shared(registry):
        registry.register("shared.http", factory=lambda: pytest.fail("opened"), required=True)

    def request(tools, context):
        context.resources.provider(reference)

    business = BusinessApp(
        (
            ModuleDefinition("alpha", first, register_resources=private),
            ModuleDefinition("beta", request),
        ),
        register_shared_resources=shared,
    )
    with pytest.raises(ValueError, match=f"beta.*{reference}"):
        create_app(Settings(), business=business)


def test_shared_resources_checked_even_if_unused():
    business = BusinessApp(
        (ModuleDefinition("alpha", first, shared_resources=("shared.missing",)),)
    )
    with pytest.raises(ValueError, match="alpha.*shared.missing"):
        create_app(Settings(), business=business)


def test_duplicate_resource_is_rejected_before_factory():
    from app.extensions import DuplicateResourceError

    def register(registry):
        for _ in range(2):
            registry.register("shared.http", factory=lambda: pytest.fail("opened"), required=True)

    with pytest.raises(DuplicateResourceError, match="shared.http"):
        create_app(Settings(), business=BusinessApp(register_shared_resources=register))


def test_private_provider_only_returns_live_instance():
    from app.extensions import CapabilityNotReadyError
    from tests.support.warehouse import Warehouse

    events, providers = [], []

    def register(resources, settings):
        resources.register("stock.client", required=True, factory=lambda: Warehouse(events))

    def tools(registry, context):
        providers.append(context.resources.provider("stock.client"))

    app = create_app(
        Settings(),
        business=BusinessApp((ModuleDefinition("stock", tools, register_resources=register),)),
    )
    get = providers[0]
    with pytest.raises(CapabilityNotReadyError):
        get()
    with TestClient(app):
        assert get() is get()
    with pytest.raises(CapabilityNotReadyError):
        get()
    assert events == ["create", "start", "close"]


def test_framework_and_generic_tests_do_not_import_example():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for folder in ("src/app/core", "tests"):
        for path in (root / folder).rglob("*.py"):
            if path.name == "test_demo.py":
                continue
            for node in ast.walk(ast.parse(path.read_bytes())):
                if isinstance(node, (ast.ImportFrom, ast.Import)):
                    imports = [alias.name for alias in node.names]
                    if isinstance(node, ast.ImportFrom):
                        imports.append(node.module or "")
                    assert all("demo" not in name.split(".") for name in imports), path
