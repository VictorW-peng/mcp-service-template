"""Exercise the complete direct-connect handoff in a disposable development copy."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from development_copy import copy_project, FIXTURE_SOURCE, tag_fixture  # noqa: E402


def run(root, *args, probe=False):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            (
                "APP_",
                "MCP_",
                "SECURITY_",
                "NACOS_",
                "SERVER_",
                "OBSERVABILITY_",
                "ALPHA_",
                "BETA_",
                "EQUIPMENT_",
                "SHARED_",
                "PYTHON",
                "VIRTUAL_ENV",
                "UV_PROJECT_ENVIRONMENT",
                "PYTEST_",
            )
        )
    }
    env.update(
        PYTHONPATH=str(root / "src"),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        UV_OFFLINE="1",
        UV_NO_PYTHON_DOWNLOADS="1",
    )
    if probe:
        env.update(
            APP_ENV="local",
            NACOS_ENABLED="false",
            NACOS_REQUIRED="false",
            SECURITY_BEARER_TOKEN="protocol-test-token",
        )
    print(">", *args, flush=True)
    subprocess.run(args, cwd=root, env=env, check=True)


def entry(root, action, *args):
    if os.name == "nt":
        run(root, "powershell.exe", "-NoProfile", "-File", "service.ps1", action, *args)
    else:
        run(root, "bash", "./service.sh", action, *args)


def replace_modules(root: Path, *, dual: bool):
    modules = root / "src/app/modules"
    if dual:
        shutil.rmtree(modules / "demo")
        (root / "tests/test_demo.py").unlink()
        (root / "tests/test_contract_snapshot.py").unlink()
        (root / "tests/contracts/demo-tools.json").unlink()
        for filename in ("alpha.py", "beta.py", "warehouse.py"):
            shutil.copyfile(root / "tests/support" / filename, modules / filename)
    else:
        (modules / "alpha.py").unlink()
    imports = "from .alpha import module as alpha\n" if dual else ""
    names = "alpha, beta" if dual else "beta,"
    (modules / "application.py").write_text(
        "from app.extensions import BusinessApp\n"
        "from .warehouse import register_shared\n"
        "from .beta import module as beta\n"
        + imports
        + f"application = BusinessApp(({names}), register_shared_resources=register_shared)\n",
        encoding="utf-8",
    )
    for environment in ("local", "test", "production"):
        path = root / f".env.{environment}"
        text = path.read_text(encoding="utf-8")
        if dual:
            text = re.sub(
                r"(?m)^# demo 示例模块\n# .*\nDEMO_MAX_ITEMS=.*\n",
                "# 可用库存上限，单位个，非敏感。\nALPHA_LIMIT=4\n",
                text,
            )
        else:
            text = text.replace("# 可用库存上限，单位个，非敏感。\nALPHA_LIMIT=4\n", "")
        version = "1.1.0" if dual else "1.2.0"
        text = re.sub(r"(?m)^APP_SERVICE_VERSION=.*", f"APP_SERVICE_VERSION={version}", text)
        path.write_text(text, encoding="utf-8")


def unpack(root: Path, destination: Path) -> Path:
    archive = root / "dist/equipment-mcp-1.0.0-source.tar.gz"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert Path(f"{archive}.sha256").read_text().strip() == f"{digest}  {archive.name}"
    with tarfile.open(archive) as bundle:
        bundle.extractall(destination, filter="data")
    release = destination / "equipment-mcp-1.0.0"
    hashes = {
        p.relative_to(release).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in release.rglob("*")
        if p.is_file() and p.name != "MANIFEST.sha256"
    }
    manifest = (release / "MANIFEST.sha256").read_text(encoding="utf-8")
    assert manifest == "".join(f"{hashes[key]}  {key}\n" for key in sorted(hashes))
    assert {
        "template.json",
        "application.json",
        "src/app/modules/beta.py",
        ".env.local",
        ".env.test",
        ".env.production",
    } <= hashes.keys()
    for key in hashes:
        assert not {
            ".venv",
            ".venv-windows",
            ".scratch",
            ".runtime",
            "tests",
            "__pycache__",
            "demo",
            "alpha.py",
        } & set(Path(key).parts), key
        assert not key.endswith((".local.local", ".test.local", ".production.local")), key
    return release


def verify(temp: Path):
    root = temp / "derived"
    copy_project(ROOT, root)
    run(
        root,
        sys.executable,
        "scripts/template.py",
        "init",
        "equipment-mcp",
        "1.0.0",
        *FIXTURE_SOURCE,
    )
    run(root, sys.executable, "scripts/template.py", "check")
    assert (root / "uv.lock").read_bytes() == (ROOT / "uv.lock").read_bytes()
    if os.name == "nt":
        entry(root, "install")
    else:
        (root / ".venv").symlink_to(ROOT / ".venv", target_is_directory=True)
    probe = root / "tests/support/probe.py"
    for dual in (True, False):
        replace_modules(root, dual=dual)
        run(root, sys.executable, "scripts/template.py", "check")
        entry(root, "verify")
        run(root, sys.executable, probe, "dual" if dual else "single", probe=True)
    (root / ".env.local.local").write_text("SECURITY_BEARER_TOKEN=private-marker")
    for directory in (".runtime", ".scratch"):
        (root / directory).mkdir(exist_ok=True)
        (root / directory / "private.py").write_text("private-marker")
    if sys.platform == "linux":
        tag_fixture(root)
        run(
            root,
            sys.executable,
            "scripts/release.py",
            "v1.0.0",
            "--artifact",
            "source",
            "--output",
            "dist",
        )
        release = unpack(root, temp / "unpacked")
        run(release, sys.executable, probe, "unpacked", probe=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="mcp-derivation-") as directory:
        verify(Path(directory).resolve())
    print("Derived service verified.")
