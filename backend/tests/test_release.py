import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest

from tests.support.delivery import IMAGE, SOURCE, git, release

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX delivery")


def test_source(project, tmp_path):
    output = tmp_path / "delivery"
    args = [*SOURCE, "--output", output]
    release(project, *args)
    archive = output / "stock-1.2.3-source.tar.gz"
    first = archive.read_bytes()
    checksum = Path(str(archive) + ".sha256")
    assert checksum.read_text() == f"{hashlib.sha256(first).hexdigest()}  {archive.name}\n"
    release(project, *SOURCE, "--output", tmp_path, tag="mcp/v1.2.3")
    assert (tmp_path / archive.name).read_bytes() == first
    with tarfile.open(archive) as bundle:
        files = {}
        for member in bundle:
            assert member.name.startswith("stock-1.2.3/")
            assert member.mode == (0o755 if member.name.endswith(".sh") else 0o644)
            files[member.name.split("/", 1)[1]] = bundle.extractfile(member).read()
    manifest = files.pop("MANIFEST.sha256")
    assert manifest.decode() == "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    )
    assert json.loads(files["release.json"])["commit"] == git(project, "rev-parse", "HEAD")
    assert {
        "service.sh",
        "scripts/linux/project.sh",
        "scripts/linux/service.sh",
        "scripts/template.py",
        "deploy/source/mcp.service.in",
        "src/app/modules/stock/resources/query.sql",
    } <= files.keys()
    assert (
        not {"service.ps1", "Dockerfile", "BUILD_ENV", "scripts/release.py", "compose.yaml"}
        & files.keys()
    )
    assert b"private-marker" not in b"".join(files.values())
    assert b"build_service" not in files["service.sh"]
    assert b"production" in files["scripts/linux/service.sh"]
    unit = files["deploy/source/mcp.service.in"]
    assert b"ExecStartPre=/bin/bash service.sh check production" in unit
    assert b"ExecStart=/bin/bash service.sh run production" in unit
    checksum.unlink()
    release(project, *args)
    assert checksum.exists()
    archive.write_bytes(b"other")
    release(project, *args, code=1)
    assert archive.read_bytes() == b"other"


def test_export_and_retry_push(project, docker, monkeypatch):
    output = docker / "delivery"
    args = [*IMAGE, "--output", output]
    release(project, *args)
    calls = (docker / "calls").read_text()
    assert "imagetools" not in calls and "push " not in calls and "pull " not in calls
    with tarfile.open(docker / "context") as tar:
        assert tar.extractfile("src/app/modules/stock/resources/query.sql").read() == b"select 1"
        assert not {"service.sh", "deploy/compose/compose.yaml", "tests/test_release.py"} & set(
            tar.getnames()
        )
        assert all(b"private-marker" not in tar.extractfile(m).read() for m in tar)
    compose = output / "stock-1.2.3-amd64-compose"
    assert {p.name for p in compose.iterdir()} == {"release.env", "compose.yaml", "deploy.sh"}
    archive = output / "stock-1.2.3-amd64.tar.gz"
    original = archive.read_bytes()
    monkeypatch.setenv("FAIL_DOCKER", "push ")
    release(project, *args, "--push", code=1)
    monkeypatch.delenv("FAIL_DOCKER")
    release(project, *args, "--push")
    assert (docker / "remote").exists()
    assert archive.read_bytes() == original
    release(project, *IMAGE, "--push")
    assert (project / "dist" / compose.name / "release.env").read_bytes() == (
        compose / "release.env"
    ).read_bytes()
    (docker / "remote").write_text(
        '{"schemaVersion":2,"config":{"digest":"sha256:' + "f" * 64 + '"}}'
    )
    release(project, *args, "--push", code=1)
    assert (docker / "calls").read_text().count("buildx build") == 1


def test_reject_unsafe_or_inconsistent_build(project, tmp_path):
    out = tmp_path / "delivery"
    args = [*SOURCE, "--output", out]
    for invalid in [
        [],
        ["--push"],
        ["--registry", "https://private-marker", "--platform", "linux/amd64", "--push"],
        [*SOURCE],
        [*args, "--push"],
    ]:
        release(project, *invalid, code=2)
    for tag in ("latest", "v1.2", "v1.2.3-rc1"):
        release(project, *args, tag=tag, code=2)
    release(project, *args, tag="v9.0.0", code=1)
    git(project, "tag", "v1.2.4")
    release(project, *args, tag="v1.2.4", code=1)
    sibling = project.parent / "other"
    sibling.write_text("changed")
    release(project, *args, code=1)
    git(project, "add", "../other")
    release(project, *args, code=1)
    git(project, "commit", "-qm", "other")
    release(project, *args, code=1)
    git(project, "tag", "-f", "v1.2.3")
    link = project / "src/link.py"
    link.symlink_to("../other")
    release(project, *args, code=1)
    git(project, "add", ".")
    git(project, "commit", "-qm", "link")
    git(project, "tag", "-f", "v1.2.3")
    release(project, *args, code=1)
    assert not out.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux lifecycle commands")
def test_development_commands_preserve_delivery(project):
    marker = project / "dist/release"
    marker.parent.mkdir()
    marker.write_text("keep")
    assert subprocess.run(["bash", "service.sh", "build"], cwd=project).returncode == 2
    subprocess.run(["bash", "service.sh", "clean"], cwd=project, check=True)
    assert marker.read_text() == "keep"


def test_template_and_compose_incompatible_name_refused(project, tmp_path):
    app = project / "application.json"
    manifest = json.loads(app.read_bytes())
    manifest["name"] = "stock.v2"
    app.write_text(json.dumps(manifest))
    args = [*SOURCE, "--output", tmp_path / "out"]
    for label in ("invalid-name", "template"):
        if label == "template":
            app.unlink()
        git(project, "add", "-u")
        git(project, "commit", "-qm", label)
        git(project, "tag", "-f", "v1.2.3")
        release(project, *args, code=1)
        assert not (tmp_path / "out").exists()


def test_arm64_and_unavailable_registry(project, docker, monkeypatch):
    args = [*IMAGE[:-1], "linux/arm64", "--push"]
    monkeypatch.setenv("FAIL_DOCKER", "imagetools inspect")
    release(project, *args, code=1)
    assert not (docker / "local").exists()
    monkeypatch.delenv("FAIL_DOCKER")
    release(project, *args)
    directory = project / "dist/stock-1.2.3-arm64-compose"
    assert "/arm64/stock:1.2.3" in (directory / "release.env").read_text()
    assert not list((project / "dist").glob("*.tar.gz"))
    release(project, *IMAGE, "--output", docker, code=1)
