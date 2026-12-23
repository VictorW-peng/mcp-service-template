from contextlib import asynccontextmanager

import pytest

from tests.support.delivery import docker, project  # noqa: F401

from tests.support.protocol import client_session, forbid_nacos, running_server


@pytest.fixture
def mcp_client():
    @asynccontextmanager
    async def connect(app):
        with running_server(app) as url:
            async with client_session(url, app.title) as session:
                yield session

    return connect


@pytest.fixture(autouse=True)
def isolated_configuration(tmp_path, monkeypatch):
    """The host's deployment and private overrides must never influence protocol tests."""
    import os
    from app.core import config

    for key in os.environ:
        if key.upper().startswith(
            (
                "APP_",
                "SERVER_",
                "MCP_",
                "NACOS_",
                "SECURITY_",
                "OBSERVABILITY_",
                "ALPHA_",
                "BETA_",
                "EQUIPMENT_",
                "SHARED_",
            )
        ):
            monkeypatch.delenv(key)
    monkeypatch.setattr(config, "SERVICE_ROOT", tmp_path)
    with forbid_nacos():
        yield


def pytest_addoption(parser):
    parser.addoption("--nacos", action="store_true", help="only offline Nacos tests")
    parser.addoption("--all", action="store_true", help="include offline Nacos tests")


def pytest_configure(config):
    if config.option.nacos and config.option.all:
        raise pytest.UsageError("--all and --nacos are mutually exclusive")


def pytest_ignore_collect(collection_path, config):
    if config.option.all:
        return None
    if collection_path.parent == config.rootpath / "tests":
        if collection_path.name == "nacos":
            return not config.option.nacos
        if config.option.nacos:
            return True
    return None
