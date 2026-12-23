import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def copy(tmp_path):
    for name in (
        "template.json",
        "uv.lock",
        "pyproject.toml",
        ".env.local",
        ".env.test",
        ".env.production",
    ):
        shutil.copyfile(ROOT / name, tmp_path / name)
    shutil.copytree(ROOT / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(
        ROOT / "scripts", tmp_path / "scripts", ignore=shutil.ignore_patterns("__pycache__")
    )
    for env in ("local", "test", "production"):
        file = tmp_path / f".env.{env}"
        lines = file.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if line.startswith(
                ("APP_SERVICE_NAME=", "APP_SERVICE_VERSION=", "OBSERVABILITY_METRICS_NAMESPACE=")
            ):
                lines[i] = line.partition("=")[0] + "="
        file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tmp_path


ORIGIN = "https://example.org/team/template"


def run(root, *args, succeeds=True, origin=True):
    if args[0] == "init" and origin:
        args += ("--template-repository", ORIGIN, "--template-commit", "a" * 40)
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "scripts/template.py", *args],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert (proc.returncode == 0) == succeeds, proc.stderr
    return proc.stdout + proc.stderr


def snapshot(root):
    return {file.name: file.read_bytes() for file in root.iterdir() if file.is_file()}


def test_offline_init_check_and_repeat(copy):
    (copy / ".env.test.local").write_text("APP_SERVICE_NAME=private")
    before = snapshot(copy)
    run(copy, "check")
    run(copy, "init", "warehouse-mcp", "1.0.0")
    app = json.loads((copy / "application.json").read_text())
    assert app == {
        "name": "warehouse-mcp",
        "version": "1.0.0",
        "template": {
            **json.loads(before["template.json"]),
            "repository": ORIGIN,
            "commit": "a" * 40,
        },
    }
    after = snapshot(copy)
    for name, data in before.items():
        if name in (".env.local", ".env.test", ".env.production"):
            data = (
                data.replace(b"APP_SERVICE_NAME=", b"APP_SERVICE_NAME=warehouse-mcp")
                .replace(b"APP_SERVICE_VERSION=", b"APP_SERVICE_VERSION=1.0.0")
                .replace(
                    b"OBSERVABILITY_METRICS_NAMESPACE=",
                    b"OBSERVABILITY_METRICS_NAMESPACE=warehouse_mcp",
                )
            )
        assert after[name] == data
    run(copy, "init", "another", "1.2.3", succeeds=False)
    assert "warehouse-mcp 1.0.0" in run(copy, "check")
    assert snapshot(copy) == after


@pytest.mark.parametrize(
    ("name", "version"),
    [
        ("../unsafe", "1.0.0"),
        ("test", "../bad"),
        ("NUL", "1.0.0"),
        ("test", "bad"),
    ],
)
def test_unsafe_identity_leaves_copy_unchanged(copy, name, version):
    before = snapshot(copy)
    run(copy, "init", name, version, succeeds=False)
    assert snapshot(copy) == before


@pytest.mark.parametrize(
    "record", ["legacy.pid", "windows/service.json", "windows/service.next.json"]
)
def test_init_refuses_old_or_unverifiable_records(copy, record):
    path = copy / ".runtime" / record
    path.parent.mkdir(parents=True)
    path.write_text("invalid")
    before = snapshot(copy)
    assert "record" in run(copy, "init", "stock", "1.0.0", succeeds=False)
    assert snapshot(copy) == before


def test_failed_promotion_rolls_back_all_files(copy, monkeypatch):
    from scripts.template import initialize

    before = snapshot(copy)
    replace = Path.replace

    def interrupted(path, target):
        if target == copy / "application.json":
            raise OSError("simulated interruption")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", interrupted)
    with pytest.raises(OSError, match="interruption"):
        initialize(copy, "stock", "1.0.0", ORIGIN, "a" * 40)
    assert snapshot(copy) == before


def test_release_and_deployment_versions_are_independent(copy):
    run(copy, "init", "stock", "1.0.0")
    file = copy / "application.json"
    app = json.loads(file.read_text())
    app["version"] = "1.0.1"
    file.write_text(json.dumps(app))
    env = copy / ".env.local"
    text = (
        env.read_text(encoding="utf-8")
        .replace("NAME=stock", "NAME=delivery")
        .replace("VERSION=1.0.0", "VERSION=2.0.0")
    )
    env.write_text(text, encoding="utf-8")
    assert "stock 1.0.1" in run(copy, "check")
    assert run(copy, "project-name").strip() == "stock"
    env.write_text(
        text.replace("NAME=delivery", "NAME=" + app["template"]["name"]), encoding="utf-8"
    )
    assert "APP_SERVICE_NAME" in run(copy, "check", succeeds=False)
    file.write_text("{")
    assert "application.json" in run(copy, "project-name", succeeds=False)


@pytest.mark.skipif(sys.platform == "win32", reason="Bash lifecycle")
def test_shell_paths_ignore_deployment_and_reject_conflicting_records(copy):
    import os

    run(copy, "init", "stock", "1.0.0")
    command = [
        "bash",
        "-ec",
        'SERVICE_ROOT="$PWD"; source scripts/linux/service.sh; VENV_PYTHON="$1"; set_process_paths; echo "$PID_FILE $PROCESS_LOG_FILE"',
        "test",
        sys.executable,
    ]

    def invoke():
        return subprocess.run(
            command,
            cwd=copy,
            capture_output=True,
            text=True,
            env={**os.environ, "APP_SERVICE_NAME": "delivery"},
        )

    result = invoke()
    assert result.returncode == 0 and "stock.pid" in result.stdout and "stock.log" in result.stdout
    runtime = copy / ".runtime"
    runtime.mkdir()
    for record in ("legacy.pid", "stock.pid", "windows/service.json"):
        path = runtime / record
        path.parent.mkdir(exist_ok=True)
        path.write_text("invalid")
        assert invoke().returncode != 0
        path.unlink()


def test_missing_application_manifest_cannot_revert_process_identity(copy):
    run(copy, "init", "stock", "1.0.0")
    (copy / "application.json").unlink()
    assert "application.json" in run(copy, "project-name", succeeds=False)


def test_check_detects_same_missing_field_in_every_environment(copy):
    for env in ("local", "test", "production"):
        file = copy / f".env.{env}"
        lines = file.read_text(encoding="utf-8").splitlines()
        file.write_text(
            "\n".join(s for s in lines if not s.startswith("SERVER_PORT=")), encoding="utf-8"
        )
    assert "SERVER_PORT" in run(copy, "check", succeeds=False)


def test_requires_origin_but_legacy_projects_can_develop(copy):
    before = snapshot(copy)
    for extra in [
        (),
        ("--template-commit", "0" * 40),
        ("--template-repository", "https://secret@example.org/a/b", "--template-commit", "a" * 40),
    ]:
        assert "secret" not in run(
            copy, "init", "stock", "1.0.0", *extra, origin=False, succeeds=False
        )
        assert snapshot(copy) == before
    run(copy, "init", "stock", "1.0.0")
    path = copy / "application.json"
    data = json.loads(path.read_text())
    del data["template"]["commit"]
    path.write_text(json.dumps(data))
    run(copy, "check", succeeds=False)
    del data["template"]["repository"]
    path.write_text(json.dumps(data))
    assert "legacy" in run(copy, "check")
