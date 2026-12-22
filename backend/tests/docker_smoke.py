"""Explicit template image acceptance test. Run with pytest tests/docker_smoke.py."""

import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from scripts.build_artifact import release_files
from tests.support.protocol import client_session

ROOT = Path(__file__).resolve().parents[1]


async def check_service(base):
    async with httpx.AsyncClient(base_url=base, trust_env=False) as client:
        assert (await client.get("/health/readiness")).status_code == 200
        assert (await client.post("/mcp", json={})).status_code == 401
        assert (await client.get("/metrics")).status_code == 401
        headers = {"Authorization": "Bearer metrics-test-token"}
        assert (await client.get("/metrics", headers=headers)).status_code == 200
    async with client_session(base + "/mcp", "mcp-service-template") as session:
        assert {t.name for t in (await session.list_tools()).tools} == {"echo", "sum_numbers"}
        result = await session.call_tool("echo", {"text": "docker"})
        assert not result.isError and result.structuredContent["text"] == "docker"
        assert (await session.call_tool("unknown_tool", {})).isError


@pytest.mark.asyncio
async def test_build_and_run_without_source(tmp_path):
    project = "mcp-smoke-" + uuid4().hex
    source, deploy = tmp_path / "source", tmp_path / "deploy"
    for name, data in release_files(ROOT).items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (source / ".env.production.local").write_text("NACOS_ENABLED=true\n")
    (source / "src/app/.env.private").write_text("marker\n")
    deploy.mkdir()
    shutil.copyfile(source / "compose.yaml", deploy / "compose.yaml")
    (deploy / ".env.production.local").write_text(
        "SECURITY_BEARER_TOKEN=protocol-test-token\nOBSERVABILITY_METRICS_TOKEN=metrics-test-token\n"
    )

    def compose(cwd, *args):
        return subprocess.check_output(
            ["docker", "compose", "-p", project, *args],
            cwd=cwd,
            env=dict(
                os.environ, MCP_IMAGE=project + ":test", MCP_PORT="0", BIND_ADDRESS="127.0.0.1"
            ),
            text=True,
        ).strip()

    compose(source, "build")
    try:
        compose(
            deploy, "up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "90"
        )
        compose(
            deploy,
            "exec",
            "-T",
            "mcp",
            ".venv/bin/python",
            "-c",
            "import os, pathlib; assert os.getuid() != 0; "
            "assert not pathlib.Path('.env.production.local').exists(); "
            "assert not pathlib.Path('src/app/.env.private').exists()",
        )
        await check_service("http://" + compose(deploy, "port", "mcp", "18082"))
    finally:
        compose(deploy, "down", "--rmi", "all")
