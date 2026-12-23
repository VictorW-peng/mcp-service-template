import os
import subprocess

import pytest

from tests.support.delivery import IMAGE, release

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX delivery")


def test_activate(project, docker):
    root = docker / "delivery"
    release(project, *IMAGE, "--output", root)
    directory = root / "stock-1.2.3-amd64-compose"
    archive = root / "stock-1.2.3-amd64.tar.gz"
    calls = docker / "calls"
    env = root / ".env.production.local"
    env.write_text("SECURITY_BEARER_TOKEN=private-marker")

    def deploy(*args, code=0, **extra):
        process = subprocess.run(
            ["bash", directory / "deploy.sh", *args],
            env=dict(os.environ, RELEASE_IMAGE="attacker", **extra),
            text=True,
            capture_output=True,
            cwd=docker,
        )
        assert process.returncode == code, process.stderr
        assert "private-marker" not in process.stderr + process.stdout + calls.read_text()

    deploy("prepare", "--pull")
    deploy("prepare", "--load", archive)
    assert "attacker" not in calls.read_text()
    deploy("prepare", "--load", archive, code=1, LOADED="other")
    deploy("activate", code=1, WRONG_ROLE="yes")
    deploy("prepare", "--load", archive, "--pull", code=2)
    archive.write_bytes(b"damage")
    deploy("prepare", "--load", archive, code=1)
    assert calls.read_text().count("load -i") == 2
    deploy("activate", code=1, FAIL_DOCKER="app.core.preflight")
    deploy("check", code=1, MCP_ENV_FILE="bad")
    env.write_text("APP_ENV=test")
    deploy("activate", code=1)
    assert " up " not in calls.read_text()
    env.write_text("SECURITY_BEARER_TOKEN=private-marker")
    deploy("activate")
    log = calls.read_text()
    assert "run --rm --no-deps -T --pull never mcp" in log
    assert "up -d --no-build --pull never --force-recreate --wait --wait-timeout 120" in log
    manifest = directory / "release.env"
    original = manifest.read_text()
    for invalid in [
        original + "UNKNOWN=value\n",
        original + "RELEASE_NAME=stock\n",
        original.replace("amd64", "arm64"),
        original.replace("stock", "other"),
    ]:
        manifest.write_text(invalid)
        deploy("activate", code=1)
    assert calls.read_text().count(" up ") == 1
