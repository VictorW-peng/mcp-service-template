"""Explicit template image acceptance test. Run with pytest tests/docker_smoke.py."""

import json
import sys
import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from scripts.development_copy import copy_project, FIXTURE_SOURCE, tag_fixture
from tests.support.protocol import client_session

ROOT = Path(__file__).resolve().parents[1]


async def check_service(base, name="mcp-service-template"):
    async with httpx.AsyncClient(base_url=base, trust_env=False) as client:
        assert (await client.get("/health/readiness")).status_code == 200
        assert (await client.post("/mcp", json={})).status_code == 401
        assert (await client.get("/metrics")).status_code == 401
        headers = {"Authorization": "Bearer metrics-test-token"}
        assert (await client.get("/metrics", headers=headers)).status_code == 200
    async with client_session(base + "/mcp", name) as session:
        assert {t.name for t in (await session.list_tools()).tools} == {"echo", "sum_numbers"}
        result = await session.call_tool("echo", {"text": "docker"})
        assert not result.isError and result.structuredContent["text"] == "docker"
        assert (await session.call_tool("unknown_tool", {})).isError


@pytest.mark.asyncio
async def test_build_and_run_without_source(tmp_path):
    project = "mcp-smoke-" + uuid4().hex
    source, deploy = tmp_path / "source", tmp_path / "deploy"
    copy_project(ROOT, source)
    (source / ".env.production.local").write_text("NACOS_ENABLED=true\n")
    (source / "src/app/.env.private").write_text("marker\n")
    add_resources(source)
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
            VERIFY_FILES + "; assert not pathlib.Path('src/app/.env.private').exists()",
        )
        await check_service("http://" + compose(deploy, "port", "mcp", "18082"))
    finally:
        compose(deploy, "down", "--rmi", "all")


def add_resources(source):
    folder = source / "src/app/modules/demo/resources"
    folder.mkdir(exist_ok=True)
    (folder / "query.sql").write_text("select 1")
    (folder / ".private.json").write_text("marker")
    (folder.parent / "private.json").write_text("marker")


VERIFY_FILES = (
    "import os,pathlib,importlib.util;assert os.getuid()==10001;assert importlib.util.find_spec('pytest') is None;"
    "p=pathlib.Path('src/app/modules/demo');assert (p/'resources/query.sql').read_text()=='select 1';"
    "assert not list(p.rglob('*private.json'));assert not pathlib.Path('.env.production.local').exists()"
)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux releases only")
@pytest.mark.parametrize("arch", ["amd64", "arm64"])
@pytest.mark.asyncio
async def test_formal_image(tmp_path, arch):
    name = "mcp-smoke-" + uuid4().hex
    source = tmp_path / "source"
    copy_project(ROOT, source)
    add_resources(source)
    (source / ".env.production.local").write_text("NACOS_ENABLED=true")
    subprocess.run(
        [sys.executable, "scripts/template.py", "init", name, "1.0.0", *FIXTURE_SOURCE],
        cwd=source,
        check=True,
    )
    tag_fixture(source)
    platform = "linux/" + arch
    image = f"registry.invalid/team/{arch}/{name}:1.0.0"
    output = tmp_path / "out"
    subprocess.run(
        [
            sys.executable,
            "scripts/release.py",
            "v1.0.0",
            "--registry",
            "registry.invalid/team",
            "--platform",
            platform,
            "--output",
            output,
        ],
        cwd=source,
        check=True,
    )
    compose = output / f"{name}-1.0.0-{arch}-compose"
    env = dict(
        os.environ,
        MCP_PORT="0",
        BIND_ADDRESS="127.0.0.1",
        MCP_ENV_FILE=str(output / ".env.production.local"),
    )
    (output / ".env.production.local").write_text(
        "SECURITY_BEARER_TOKEN=protocol-test-token\nOBSERVABILITY_METRICS_TOKEN=metrics-test-token\n"
    )

    def run(*args):
        return subprocess.check_output(args, cwd=compose, env=env, text=True).strip()

    for line in (compose / "release.env").read_text().splitlines():
        key, value = line.split("=", 1)
        env[key] = value
    cmd = [
        "docker",
        "compose",
        "-p",
        name,
        "--env-file",
        "/dev/null",
        "-f",
        str(compose / "compose.yaml"),
    ]
    try:
        info = json.loads(run("docker", "image", "inspect", image))[0]
        assert (
            info["Architecture"] == arch
            and info["Config"]["Labels"]["io.agentos.image.role"] == "mcp"
        )
        assert info["Id"] == env["RELEASE_IMAGE_ID"]
        run(
            "docker",
            "run",
            "--rm",
            "--pull",
            "never",
            "--platform",
            platform,
            image,
            ".venv/bin/python",
            "-c",
            VERIFY_FILES,
        )
        engine = run("docker", "info", "--format", "{{.Architecture}}")
        if {"x86_64": "amd64", "aarch64": "arm64"}.get(engine, engine) == arch:
            run("bash", "deploy.sh", "prepare", "--load", output / f"{name}-1.0.0-{arch}.tar.gz")
            run("bash", "deploy.sh", "activate")
        else:
            run(
                *cmd, "up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "120"
            )
        await check_service("http://" + run(*cmd, "port", "mcp", "18082"), name)
    finally:
        run(*cmd, "down")
        run("docker", "image", "rm", image)
