#!/usr/bin/env python3
"""Build a disposable derived project, enable equipment, and verify delivery."""

from __future__ import annotations

import argparse
import importlib.metadata
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scripts.build_artifact import release_files  # noqa: E402

EXTERNAL_TOKEN = "protocol-test-token"
EXTERNAL_CLIENT_PROBE = ROOT / "examples/equipment/external_client_probe.py"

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


SERVER_RUNNER_SOURCE = r"""
import json
import os
import sys
from pathlib import Path

import uvicorn

from app.main import app

_counts = {}
_counts_file = Path(os.environ["VERIFY_COUNTS_FILE"])
_manager = app.state.mcp._tool_manager
_original = _manager.call_tool


async def _counted(*args, **kwargs):
    name = args[0] if args else kwargs.get("name")
    _counts[name] = _counts.get(name, 0) + 1
    _counts_file.write_text(json.dumps(_counts, ensure_ascii=False), encoding="utf-8")
    return await _original(*args, **kwargs)


_manager.call_tool = _counted

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="error")
"""


def _instrument_call_counts(app) -> dict[str, int]:
    """Count actual tools/call executions for the external protocol probe."""
    from fastapi.responses import JSONResponse

    counts: dict[str, int] = {}
    manager = app.state.mcp._tool_manager
    original = manager.call_tool

    async def counted(*args, **kwargs):
        name = args[0] if args else kwargs.get("name")
        counts[name] = counts.get(name, 0) + 1
        return await original(*args, **kwargs)

    manager.call_tool = counted

    @app.get("/__verify_counts")
    def verify_counts():
        return JSONResponse(counts)

    return counts


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _server_env(root: Path, **overrides: str) -> dict[str, str]:
    env = _environment(root)
    env.update(
        APP_ENV="local",
        SECURITY_BEARER_TOKEN=EXTERNAL_TOKEN,
        NACOS_ENABLED="false",
        NACOS_REQUIRED="false",
    )
    env.update(overrides)
    return env


def _start_external_server(root: Path, env: dict[str, str], temp: Path, label: str):
    port = _free_port()
    runner = temp / f"external-server-{label}.py"
    runner.write_text(SERVER_RUNNER_SOURCE, encoding="utf-8")
    counts_path = temp / f"external-server-{label}-counts.json"
    env = {**env, "VERIFY_COUNTS_FILE": str(counts_path)}
    log_path = temp / f"external-server-{label}.log"
    with log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            [sys.executable, str(runner), str(port)],
            cwd=root,
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
    root_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"external server exited early: {log_path.read_text(encoding='utf-8')[-2000:]}"
            )
        try:
            response = httpx.get(f"{root_url}/health/readiness", timeout=1, trust_env=False)
            if response.status_code == 200:
                return process, root_url, log_path, counts_path
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    process.kill()
    raise RuntimeError("external server did not become ready")


def _stop_external_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=20)


def _read_verify_counts(counts_path: Path) -> dict[str, int]:
    if not counts_path.exists():
        return {}
    return json.loads(counts_path.read_text(encoding="utf-8"))


def _run_external_client(external_python: Path, args: list[str], *, timeout: float = 120):
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in {"PYTHONPATH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"}
    }
    command = [str(external_python), str(EXTERNAL_CLIENT_PROBE), *args]
    result = subprocess.run(
        command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout
    )
    if result.returncode != 0:
        raise RuntimeError(
            "external client probe failed:\n"
            + result.stdout[-4000:]
            + "\n"
            + result.stderr[-4000:]
        )
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            "external client probe did not return JSON evidence: "
            + result.stdout[-1000:]
        ) from exc


def _build_fault_probe_app():
    from mcp.types import CallToolResult, TextContent

    from app.core.application import create_app
    from app.core.config import Settings
    from app.extensions import BusinessApp, ModuleDefinition, ToolMetadata

    def register(tools, context):
        def add(name: str, factory) -> None:
            def fault_probe() -> CallToolResult:
                """Return a test-controlled malformed protocol result."""
                return factory()

            fault_probe.__name__ = name
            fault_probe.__annotations__["return"] = CallToolResult
            tools.tool(
                name=name,
                metadata=ToolMetadata(read_only=True),
                structured_output=False,
            )(fault_probe)

        add(
            "fault_missing_metadata",
            lambda: CallToolResult(
                content=[TextContent(type="text", text="受控失败")], isError=True
            ),
        )
        add(
            "fault_unknown_code",
            lambda: CallToolResult(
                content=[TextContent(type="text", text="受控失败")],
                isError=True,
                _meta={
                    "app/tool_error": {
                        "code": "FUTURE_UNKNOWN",
                        "execution_state": "unknown",
                        "request_id": "fault-unknown",
                        "business_code": None,
                    }
                },
            ),
        )
        add(
            "fault_invalid_state",
            lambda: CallToolResult(
                content=[TextContent(type="text", text="受控失败")],
                isError=True,
                _meta={
                    "app/tool_error": {
                        "code": "DEPENDENCY_TIMEOUT",
                        "execution_state": "in_progress",
                        "request_id": "fault-state",
                        "business_code": None,
                    }
                },
            ),
        )
        add(
            "fault_missing_success",
            lambda: CallToolResult(content=[], isError=False),
        )

    app = create_app(
        Settings(security_bearer_token=EXTERNAL_TOKEN, nacos_enabled=False),
        business=BusinessApp((ModuleDefinition("fault_probe", register),)),
    )
    _instrument_call_counts(app)
    return app


class _SlowEquipmentUpstream(BaseHTTPRequestHandler):
    delay_seconds = 15.0

    def do_GET(self):
        time.sleep(self.delay_seconds)
        body = json.dumps(
            {"workshop_id": "W01", "device_id": "A08", "status": "too slow"}
        ).encode("utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *_args):
        return


def _verify_external_client(external_python: Path, release: Path, temp: Path) -> dict:
    if not external_python.is_file():
        raise ValueError(f"external client interpreter is not a file: {external_python}")

    server_sdk = importlib.metadata.version("mcp")
    local_env = (release / ".env.local").read_text(encoding="utf-8")
    definition_version = next(
        line.split("=", 1)[1].strip()
        for line in local_env.splitlines()
        if line.startswith("APP_SERVICE_VERSION=")
    )
    service_name = next(
        line.split("=", 1)[1].strip()
        for line in local_env.splitlines()
        if line.startswith("APP_SERVICE_NAME=")
    )

    evidence: dict = {"server_sdk": server_sdk, "definition_version": definition_version}

    # T51 + T52: real static direct connection through the Agent 2.3.0 Client.
    server, root_url, _, counts_path = _start_external_server(
        release,
        _server_env(release),
        temp,
        "standard",
    )
    try:
        assert _read_verify_counts(counts_path) == {}
        standard = _run_external_client(
            external_python,
            [
                "--url", root_url + "/mcp", "--token", EXTERNAL_TOKEN,
                "--suite", "standard",
                "--definition-version", definition_version,
                "--service-name", service_name,
                "--server-sdk", server_sdk,
            ],
        )
        assert standard["client_sdk"] == "2.3.0"
        assert standard["definition_version"] == definition_version
        assert standard["protocol_version"] == "2025-11-25"
        counts = _read_verify_counts(counts_path)
        assert counts == standard["client_call_counts"] == {"status": 1, "alarms": 4}
        standard["server_call_counts"] = counts
        evidence["standard"] = standard
    finally:
        _stop_external_server(server)

    # T53: malformed metadata and missing success data must not be read as success.
    from tests.support.protocol import running_server

    fault_app = _build_fault_probe_app()
    fault_counts = _instrument_call_counts(fault_app)
    with running_server(fault_app) as mcp_url:
        root_url = mcp_url.removesuffix("/mcp")
        faults = _run_external_client(
            external_python,
            ["--url", mcp_url, "--token", EXTERNAL_TOKEN, "--suite", "faults"],
        )
        assert fault_counts == {
            "fault_missing_metadata": 1,
            "fault_unknown_code": 1,
            "fault_invalid_state": 1,
            "fault_missing_success": 1,
        }
        faults["server_call_counts"] = dict(fault_counts)
        evidence["faults"] = faults

    # Two distinct timeouts: service dependency timeout at the default 10s budget
    # and a client-first abort at 1s while the Agent budget stays 20s.
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), _SlowEquipmentUpstream)
    upstream.daemon_threads = True
    threading.Thread(
        target=upstream.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    ).start()
    try:
        slow_url = f"http://127.0.0.1:{upstream.server_address[1]}"
        timeout_server, timeout_root, _, timeout_counts_path = _start_external_server(
            release,
            _server_env(
                release,
                EQUIPMENT_SOURCE="http",
                EQUIPMENT_HTTP_MOCK_ENABLED="false",
                EQUIPMENT_BASE_URL=slow_url,
                EQUIPMENT_API_TOKEN="verify-upstream-token",
            ),
            temp,
            "timeouts",
        )
        try:
            timeout_evidence = _run_external_client(
                external_python,
                [
                    "--url", timeout_root + "/mcp", "--token", EXTERNAL_TOKEN,
                    "--suite", "timeouts",
                    "--dependency-budget", "10",
                    "--agent-budget", "20",
                    "--client-timeout", "1",
                ],
                timeout=120,
            )
            deadline = time.monotonic() + 5
            counts = {}
            while time.monotonic() < deadline:
                counts = _read_verify_counts(timeout_counts_path)
                if counts == {"alarms": 2}:
                    break
                time.sleep(0.1)
            assert counts == {"alarms": 2}
            timeout_evidence["server_call_counts"] = counts
            evidence["timeouts"] = timeout_evidence
        finally:
            _stop_external_server(timeout_server)
    finally:
        upstream.shutdown()
        upstream.server_close()

    evidence_path = temp / "external-client-evidence.json"
    evidence_path.write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print("EXTERNAL_CLIENT_EVIDENCE " + json.dumps(evidence, ensure_ascii=False))
    print("External client 2.3.0 probe passed for T51–T53.")
    return evidence


def verify(external_client_python: Path | None = None) -> None:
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
        if external_client_python is None:
            print("External client probe skipped: pass --external-client-python explicitly.")
        else:
            _verify_external_client(external_client_python, release, temp)
    print("Equipment derivation, tests, snapshot, build and unpacked probe passed.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--external-client-python",
        type=Path,
        default=None,
        help="Explicit interpreter for the optional MCP 2.3.0 client probe; never auto-discovered.",
    )
    args = parser.parse_args(argv)
    verify(args.external_client_python)


if __name__ == "__main__":
    main()
