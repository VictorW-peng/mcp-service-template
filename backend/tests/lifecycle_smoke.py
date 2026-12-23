"""Explicit POSIX lifecycle acceptance test on a disposable copy."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import tarfile

import pytest

from scripts.development_copy import copy_project, FIXTURE_SOURCE, tag_fixture

ROOT = Path(__file__).resolve().parents[1]


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux service lifecycle")


@pytest.mark.parametrize("layout", ["local", "production", "unpacked"])
def test_lifecycle(tmp_path, layout):
    root = tmp_path / "service copy"
    copy_project(ROOT, root)
    environment = "local" if layout == "local" else "production"
    if environment == "local":
        (root / ".venv").symlink_to(ROOT / ".venv", target_is_directory=True)
    else:
        subprocess.run(
            [sys.executable, "scripts/template.py", "init", "stock", "1.0.0", *FIXTURE_SOURCE],
            cwd=root,
            check=True,
        )
        if layout == "unpacked":
            tag_fixture(root)
            subprocess.run(
                [
                    sys.executable,
                    "scripts/release.py",
                    "v1.0.0",
                    "--artifact",
                    "source",
                    "--output",
                    tmp_path,
                ],
                cwd=root,
                check=True,
            )
            with tarfile.open(tmp_path / "stock-1.0.0-source.tar.gz") as archive:
                archive.extractall(tmp_path, filter="data")
            root = tmp_path / "stock-1.0.0"
        subprocess.run(["bash", "service.sh", "install", "production"], cwd=root, check=True)
        subprocess.run(
            [
                root / ".venv/bin/python",
                "-c",
                "import importlib.util;assert importlib.util.find_spec('pytest') is None",
            ],
            cwd=root,
            check=True,
        )

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        os.environ,
        SERVER_PORT=str(port),
        NACOS_ENABLED="false",
        SECURITY_BEARER_TOKEN="protocol-test-token",
        OBSERVABILITY_METRICS_TOKEN="metrics-test-token",
    )

    def service(*args, code=0, **changes):
        proc = subprocess.run(
            ["bash", "service.sh", *args],
            cwd=root,
            env={**env, **changes},
            timeout=110,
            text=True,
            capture_output=True,
        )
        assert proc.returncode == code, proc.stderr + proc.stdout
        return proc.stdout

    name = "mcp-service-template" if layout == "local" else "stock"
    pid = root / ".runtime" / f"{name}.pid"
    if environment == "production":
        service("check", "production")
    try:
        service("start", environment)
        first = pid.read_bytes()
        assert "ready:" in service("status")
        service("start", environment)
        service("clean", code=2 if layout == "unpacked" else 1)
        assert pid.with_suffix(".log").exists()
        pid.write_text(str(os.getpid()))
        try:
            service("stop", code=1)
        finally:
            pid.write_bytes(first)
        service("restart", environment, SERVER_PORT="invalid", code=1)
        assert pid.read_bytes() == first and "ready:" in service("status")
        service("restart", environment)
        assert pid.read_bytes() != first
    finally:
        service("stop")
    service("status", code=3)
