import asyncio

import pytest

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import BusinessApp, CallRunner, ModuleDefinition, ToolMetadata


@pytest.mark.asyncio
async def test_lifespan_closes_admission_before_resources_close(mcp_client):
    state = {}

    def register_resources(registry, settings):
        runner = CallRunner(registry.execution, "application-shutdown")
        state["runner"] = runner

        class Client:
            async def start(self):
                return None

            async def close(self):
                state["admission_closed_at_close"] = runner.admission_closed

        registry.register("sample.client", factory=Client, required=True)

    def register_tools(tools, context):
        runner = state["runner"]

        @tools.tool(metadata=ToolMetadata(read_only=True))
        async def fast() -> str:
            """Run a short controlled call."""
            return await runner.run_async(lambda: asyncio.sleep(0, result="ok"))

    app = create_app(
        Settings(),
        business=BusinessApp(
            (ModuleDefinition("sample", register_tools, register_resources=register_resources),)
        ),
    )
    async with mcp_client(app) as session:
        result = await session.call_tool("fast", {})
        assert not result.isError and result.content[0].text == "ok"
    assert state["admission_closed_at_close"] is True
    assert state["runner"].admission_closed is True
