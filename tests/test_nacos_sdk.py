"""Pin the Nacos SDK surface the registration adapter depends on."""

from v2.nacos.ai.nacos_ai_service import NacosAIService


def test_ai_service_exposes_registration_operations():
    for name in (
        "get_mcp_server",
        "release_mcp_server",
        "register_mcp_server_endpoint",
        "shutdown",
    ):
        assert callable(getattr(NacosAIService, name))


def test_mcp_models_accept_the_contract_we_build():
    from v2.nacos.ai.model.mcp.mcp import (
        McpServerBasicInfo,
        McpToolSpecification,
        ServerVersionDetail,
    )

    server = McpServerBasicInfo(
        name="demo",
        description="demo",
        protocol="streamable-http",
        versionDetail=ServerVersionDetail(version="1.0.0"),
    )
    tools = McpToolSpecification(
        tools=[
            {
                "name": "add",
                "description": "add two integers",
                "inputSchema": {
                    "type": "object",
                    "properties": {"a": {"type": "integer"}},
                    "required": ["a"],
                },
            }
        ]
    )
    assert server.name == "demo"
    assert tools.tools
    assert tools.tools[0].name == "add"
