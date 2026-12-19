#!/usr/bin/env python3
"""Build a disposable derived project, enable equipment, and verify delivery."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scripts.build_artifact import release_files  # noqa: E402

BLOCKED_ENV = (
    "APP_",
    "SERVER_",
    "MCP_",
    "NACOS_",
    "SECURITY_",
    "OBSERVABILITY_",
    "DEMO_",
    "EQUIPMENT_",
    "SHARED_",
    "ALPHA_",
    "BETA_",
    "PYTHON",
    "VIRTUAL_ENV",
    "UV_PROJECT_ENVIRONMENT",
    "PYTEST_",
)


def _ignore(_directory: str, names: list[str]) -> list[str]:
    return [name for name in names if name == "__pycache__" or name == ".DS_Store"]


def _environment(root: Path) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(BLOCKED_ENV)
    }
    env.update(
        PYTHONPATH=str(root / "src"),
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        UV_OFFLINE="1",
        UV_NO_PYTHON_DOWNLOADS="1",
        UV_CACHE_DIR=str(root / ".uv-cache"),
    )
    return env


def _run(root: Path, *args: object) -> None:
    print(">", *args, flush=True)
    subprocess.run([str(arg) for arg in args], cwd=root, env=_environment(root), check=True)


def _entry(root: Path, action: str, *args: str) -> None:
    if os.name == "nt":
        _run(root, "powershell.exe", "-NoProfile", "-File", f"windows/{action}.ps1", *args)
    elif action == "install":
        (root / ".venv").symlink_to(ROOT / ".venv", target_is_directory=True)
    else:
        _run(root, "bash", f"./{action}.sh", *args)


def _equipment_block(environment: str) -> str:
    mock = "true" if environment == "local" else "false"
    return "\n".join(
        [
            "# 设备巡检示例（此独立派生工程启用）",
            "# 设备数据源，可选 http、async_sdk、sync_sdk、query，默认 http，单位无，非敏感。",
            "EQUIPMENT_SOURCE=http",
            "# 是否启用 HTTP 模拟数据源，仅 local 可为 true，单位无，非敏感。",
            f"EQUIPMENT_HTTP_MOCK_ENABLED={mock}",
            "# 真实 HTTP 上游基础地址，主机:端口，空表示未配置，单位无，非敏感。",
            "EQUIPMENT_BASE_URL=",
            "# 真实 HTTP 上游访问令牌，高敏感，仅从环境或私有配置注入，单位无。",
            "EQUIPMENT_API_TOKEN=",
            "# 设备数据源单次调用总时限，单位秒，空表示继承公共总时限，最多 60，非敏感。",
            "EQUIPMENT_TIMEOUT_SECONDS=",
            "# 单次告警查询最多返回条数，单位条，空表示继承公共上限，最多 1000，非敏感。",
            "EQUIPMENT_MAX_ROWS=",
            "",
        ]
    )


def _remove_demo_config(text: str) -> str:
    lines = text.splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith("DEMO_MAX_ITEMS="))
    start = index
    while start > 0 and lines[start - 1].startswith("#"):
        start -= 1
    del lines[start : index + 1]
    return "\n".join(lines) + "\n"


def _enable_example(root: Path) -> None:
    shutil.copytree(
        ROOT / "examples/equipment/src", root / "src", dirs_exist_ok=True, ignore=_ignore
    )
    shutil.copytree(
        ROOT / "examples/equipment/tests/equipment",
        root / "tests/equipment",
        ignore=_ignore,
    )
    shutil.copytree(
        ROOT / "examples/equipment/tests/contracts",
        root / "tests/contracts",
        dirs_exist_ok=True,
        ignore=_ignore,
    )
    shutil.rmtree(root / "src/app/modules/demo")
    for name in (
        "tests/test_demo.py",
        "tests/test_contract_snapshot.py",
        "tests/contracts/demo-tools.json",
    ):
        (root / name).unlink(missing_ok=True)
    for environment in ("local", "test", "production"):
        path = root / f".env.{environment}"
        text = _remove_demo_config(path.read_text(encoding="utf-8"))
        path.write_text(text + _equipment_block(environment), encoding="utf-8")
    _run(root, sys.executable, "-I", "scripts/template.py", "init", "equipment", "1.0.0")
    for environment in ("local", "test", "production"):
        path = root / f".env.{environment}"
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"(?m)^APP_SERVICE_VERSION=.*$", "APP_SERVICE_VERSION=1.3", text)
        path.write_text(text, encoding="utf-8")
    _run(root, sys.executable, "-I", "scripts/template.py", "check")


PROBE_SOURCE = r"""
import asyncio
import os
import sys
from pathlib import Path

import httpx

repo = Path(os.environ["VERIFY_REPO_ROOT"]).resolve()
sys.path.insert(0, str(repo))
from tests.support.protocol import client_session, running_server


async def probe() -> None:
    import app.main

    assert Path(app.main.__file__).resolve() == Path.cwd() / "src/app/main.py"
    app = app.main.app
    with running_server(app) as url:
        async with httpx.AsyncClient(trust_env=False) as http:
            readiness = await http.get(url.removesuffix("/mcp") + "/health/readiness")
            assert readiness.status_code == 200, readiness.text
            assert readiness.json()["modules"] == ["equipment"]
            assert (await http.post(url, json={})).status_code == 401
        async with client_session(url, app.title) as session:
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert set(tools) == {"status", "alarms"}
            assert tools["status"].inputSchema["additionalProperties"] is False
            assert tools["alarms"].inputSchema["additionalProperties"] is False
            status = await session.call_tool(
                "status", {"workshop_id": "W01", "device_id": "A08"}
            )
            assert not status.isError
            assert status.content == []
            assert status.structuredContent["status"] == "主轴温度异常"
            assert status.structuredContent["result_meta"]["sources"][0]["code"] == "equipment_mock"
            alarms = await session.call_tool(
                "alarms", {"workshop_id": "W01", "device_id": "A08"}
            )
            assert not alarms.isError
            assert alarms.content == []
            assert alarms.structuredContent["count"] == 4
            assert alarms.structuredContent["total"] == 4
            assert alarms.structuredContent["truncated"] is False
            rejected = await session.call_tool(
                "alarms",
                {"workshop_id": "W01", "device_id": "A08", "limit": 1},
            )
            assert rejected.isError
            assert rejected.meta["app/tool_error"]["code"] == "INVALID_ARGUMENT"
            assert rejected.structuredContent is None
    print("unpacked release probe passed", flush=True)


if __name__ == "__main__":
    asyncio.run(probe())
"""


def _verify_archive(derived: Path, temp: Path) -> Path:
    archive = derived / "dist/equipment-1.0.0-local.tar.gz"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum = Path(f"{archive}.sha256").read_text(encoding="utf-8")
    assert checksum == f"{digest}  {archive.name}\n"
    unpacked = temp / "unpacked"
    unpacked.mkdir()
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getnames()
        assert all(name.startswith("equipment-1.0.0/") for name in members)
        bundle.extractall(unpacked, filter="data")
    release = unpacked / "equipment-1.0.0"
    assert (release / "BUILD_ENV").read_text(encoding="utf-8").strip() == "local"
    files = {
        path.relative_to(release).as_posix(): path
        for path in release.rglob("*")
        if path.is_file() and path.name != "MANIFEST.sha256"
    }
    manifest = (release / "MANIFEST.sha256").read_text(encoding="utf-8")
    lines = [line.split("  ", 1) for line in manifest.splitlines()]
    assert {name for _digest, name in lines} == set(files)
    for digest_line, name in lines:
        assert hashlib.sha256(files[name].read_bytes()).hexdigest() == digest_line, name
    assert "src/app/modules/equipment/module.py" in files
    assert "src/app/modules/equipment/mock/data.py" in files
    for name in files:
        parts = set(Path(name).parts)
        assert not ({"tests", "examples", ".scratch", ".runtime", ".venv", "demo"} & parts), name
        assert not name.endswith((".local.local", ".test.local", ".production.local")), name
    return release


def _probe_release(release: Path, temp: Path) -> None:
    probe = temp / "probe_release.py"
    probe.write_text(PROBE_SOURCE, encoding="utf-8")
    env = _environment(release)
    env["VERIFY_REPO_ROOT"] = str(ROOT)
    env["SECURITY_BEARER_TOKEN"] = "protocol-test-token"
    env["NACOS_ENABLED"] = "false"
    env["NACOS_REQUIRED"] = "false"
    print(">", sys.executable, probe, flush=True)
    subprocess.run([sys.executable, str(probe)], cwd=release, env=env, check=True)


def verify() -> None:
    with TemporaryDirectory(prefix="mcp-equipment-verify-") as directory:
        temp = Path(directory).resolve()
        derived = temp / "derived"
        derived.mkdir()
        for name, data in release_files(ROOT).items():
            path = derived / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        shutil.copytree(ROOT / "tests", derived / "tests", ignore=_ignore)
        shutil.copytree(ROOT / "windows/tests", derived / "windows/tests", ignore=_ignore)
        _enable_example(derived)
        _entry(derived, "install")
        _entry(derived, "verify")
        _run(
            derived,
            sys.executable,
            "scripts/contract_snapshot.py",
            "--snapshot",
            "tests/contracts/equipment-tools.json",
        )
        _entry(derived, "build", "local")
        release = _verify_archive(derived, temp)
        _probe_release(release, temp)
    print("Equipment derivation, tests, snapshot, build and unpacked probe passed.")


if __name__ == "__main__":
    verify()
