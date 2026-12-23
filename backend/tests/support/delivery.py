"""Exercise the CLI on real Git trees, substituting only platform and Docker on macOS."""

import os
from pathlib import Path
from scripts.development_copy import copy_project
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]

SOURCE = ["--artifact", "source"]


def git(root, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "user.name=Tester",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "tag.gpgsign=false",
            *args,
        ],
        cwd=root,
        text=True,
    ).strip()


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "repo"
    root = repo / "backend"
    copy_project(ROOT, root)
    for env in ("local", "test", "production"):
        import re

        path = root / f".env.{env}"
        path.write_text(
            re.sub(
                r"(?m)^(APP_SERVICE_NAME|APP_SERVICE_VERSION|OBSERVABILITY_METRICS_NAMESPACE)=.*",
                r"\1=",
                path.read_text(),
            )
        )
    subprocess.run(
        [
            sys.executable,
            "scripts/template.py",
            "init",
            "stock",
            "1.2.3",
            "--template-repository",
            "https://example.org/team/template",
            "--template-commit",
            "a" * 40,
        ],
        cwd=root,
        check=True,
    )
    git(repo, "init", "-q")
    (repo / "other").write_text("private-marker")
    (root / ".env.test.local").write_text("private-marker")
    res = root / "src/app/modules/stock/resources"
    res.mkdir(parents=True, exist_ok=True)
    (res / "query.sql").write_text("select 1")
    (res.parent / "query.sql").write_text("private-marker")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first")
    git(repo, "tag", "v1.2.3")
    git(repo, "tag", "-a", "mcp/v1.2.3", "-m", "release")
    return root


def release(root, *args, tag="v1.2.3", code=0):
    command = [sys.executable, "scripts/release.py"]
    if sys.platform != "linux":
        command = [
            sys.executable,
            "-c",
            "import platform,runpy,sys; platform.system=lambda:'Linux';sys.path.insert(0,'scripts');runpy.run_path('scripts/release.py',run_name='__main__')",
        ]
    proc = subprocess.run([*command, tag, *args], cwd=root, text=True, capture_output=True)
    assert proc.returncode == code, proc.stdout + proc.stderr
    assert "private-marker" not in proc.stderr + proc.stdout
    return proc.stdout + proc.stderr


IMAGE = ["--registry", "registry.example.org/team", "--platform", "linux/amd64"]


@pytest.fixture
def docker(tmp_path, monkeypatch):
    binary = tmp_path / "docker"
    binary.write_text(
        "#!" + sys.executable + "\n" + (ROOT / "tests/support/docker_cli.py").read_text()
    )
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    return tmp_path
