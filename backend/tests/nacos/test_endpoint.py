import pytest
from pydantic import ValidationError
from app.core.config import Settings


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
