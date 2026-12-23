"""Exercise standalone projects, exclusion rules and failed delivery retries."""

import io
import json
import os
import tarfile

import pytest

from tests.support.delivery import IMAGE, SOURCE, git, release

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX delivery")


def snapshot(root):
    git(root, "add", "-f", "src", ".env.production", "uv.lock", "application.json")
    git(root, "commit", "-qm", "fixture")
    git(root, "tag", "-f", "v1.2.3")


def test_standalone_matching_resource_files(project, docker):
    root = project.rename(docker / "standalone")
    git(root, "init", "-q")
    git(root, "add", ".")
    folder = root / "src/app/modules/stock/resources/text"
    folder.mkdir()
    for ext in ("json", "yaml", "yml", "sql", "txt", "md", "html", "jinja2"):
        (folder / ("example." + ext)).write_text(ext)
    (folder / ".secret.py").write_text("private-marker")
    (folder / "extra.ini").write_text("private-marker")
    snapshot(root)
    out = docker / "out"
    release(root, *SOURCE, "--output", out)
    release(root, *IMAGE, "--output", out)
    with tarfile.open(out / "stock-1.2.3-source.tar.gz") as tar:
        source = {
            m.name.split("/", 1)[1]: tar.extractfile(m).read() for m in tar if "/src/" in m.name
        }
    with tarfile.open(docker / "context") as tar:
        image = {m.name: tar.extractfile(m).read() for m in tar if m.name.startswith("src/")}
    assert image == source
    assert b"private-marker" not in b"".join(image.values())
    assert {data for name, data in image.items() if "/resources/text/" in name} == set(
        b"json yaml yml sql txt md html jinja2".split()
    )
    assert not any("examples" in name.split("/") or "tests" in name.split("/") for name in image)


def test_bad_source_inputs(project, tmp_path):
    out = tmp_path / "out"

    def reject():
        snapshot(project)
        release(project, *SOURCE, "--output", out, code=1)
        assert not out.exists()

    path = project / "application.json"
    original = path.read_text()
    data = json.loads(original)
    del data["template"]["repository"], data["template"]["commit"]
    path.write_text(json.dumps(data))
    reject()
    path.write_text(original.replace('"name": "stock"', '"name":"a","name":"stock"'))
    reject()
    path.write_text(original)
    config = project / ".env.production"
    env = config.read_text()
    config.write_text(env.replace("NACOS_PASSWORD=", "NACOS_PASSWORD=private-marker"))
    reject()
    config.write_text(env)
    lock = project / "uv.lock"
    lock.write_text("invalid lock")
    reject()
    assert lock.read_text() == "invalid lock"


def test_failed_export_keeps_verified_compose(project, docker, monkeypatch):
    args = [*IMAGE, "--output", docker]
    monkeypatch.setenv("FAIL_DOCKER", "save ")
    release(project, *args, code=1)
    assert not list(docker.glob("*.tar.gz*"))
    compose = next(docker.glob("*-compose"))
    manifest = (compose / "release.env").read_bytes()
    monkeypatch.delenv("FAIL_DOCKER")
    release(project, *args)
    assert (compose / "release.env").read_bytes() == manifest
    (compose / "extra").write_text("do not remove")
    release(project, *args, code=1)
    assert (compose / "extra").read_text() == "do not remove"


def test_failed_write_preserves_existing_output(project, tmp_path):
    output = tmp_path / "delivery"
    output.mkdir()
    archive = output / "stock-1.2.3-source.tar.gz"
    checksum = output / (archive.name + ".sha256")
    checksum.symlink_to(project / "template.json")
    before = checksum.read_bytes()
    release(project, *SOURCE, "--output", output, code=1)
    assert checksum.read_bytes() == before and set(output.iterdir()) == {checksum}


def test_extra_members_never_receive_replacement_checksum(project, docker):
    args = [*IMAGE, "--output", docker]
    release(project, *args)
    archive = next(docker.glob("*.tar.gz"))
    checksum = next(docker.glob("*.sha256"))
    checksum.unlink()
    with (
        tarfile.open(fileobj=io.BytesIO(archive.read_bytes())) as original,
        tarfile.open(archive, "w:gz") as modified,
    ):
        for item in original:
            modified.addfile(item, original.extractfile(item))
        modified.addfile(tarfile.TarInfo("unexpected"))
    release(project, *args, code=1)
    assert not checksum.exists()


@pytest.mark.parametrize("fault", ["write", "rename", "compress"])
def test_interrupted_publication(project, docker, monkeypatch, fault):
    # Inject filesystem and compressor failures at the command's OS boundary.
    (docker / "sitecustomize.py").write_text("""
import gzip,os
def fail(*args,**kwargs):
    raise OSError("private-marker")
if os.environ["FAULT"]=="rename":
    os.rename=fail
elif os.environ["FAULT"]=="write":
    os.link=fail
else:
    gzip.GzipFile.write=fail
""")
    monkeypatch.setenv("PYTHONPATH", str(docker))
    monkeypatch.setenv("FAULT", fault)
    output = docker / "delivery"
    output.mkdir()
    keep = output / "other"
    keep.write_text("preserve")
    args = IMAGE if fault == "rename" else SOURCE
    release(project, *args, "--output", output, code=1)
    assert list(output.iterdir()) == [keep] and keep.read_text() == "preserve"
