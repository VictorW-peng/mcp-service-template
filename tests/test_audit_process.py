"""Exercise audit shutdown across the interpreter boundary, including logging cleanup."""

import os
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_probe(tmp_path, source, *args):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("APP_", "SERVER_", "OBSERVABILITY_", "SECURITY_", "MCP_", "NACOS_", "PYTHON")
        )
    }
    setup = f"""
import asyncio, sys, time, threading
sys.path[:0] = [{str(ROOT / "src")!r}, {str(ROOT)!r}]
from tests.support.observability import build
"""
    proc = subprocess.run(
        [sys.executable, "-I", "-c", setup + dedent(source), *args],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=12,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout + proc.stderr


@pytest.mark.parametrize("level", ["INFO", "ERROR"])
def test_losses_visible_without_metrics(tmp_path, level):
    output = run_probe(
        tmp_path,
        """
        class Failing:
            def __init__(self):
                self.attempts = []
                self.entered = asyncio.Event()
                self.release = asyncio.Event()
            async def write(self, event):
                self.attempts.append(event.request_id)
                self.entered.set()
                await self.release.wait()
                raise RuntimeError("private-marker")

        async def main():
            sink = Failing()
            app = build(sink, observability_metrics_enabled=False,
                        observability_audit_queue_size=1,
                        observability_log_level=sys.argv[1])
            async with app.router.lifespan_context(app):
                for value in range(1, 7):
                    assert not (await app.state.mcp.call_tool("probe", {"value": value})).isError
                    if value == 1:
                        await asyncio.wait_for(sink.entered.wait(), 1)
                sink.release.set()
            assert len(sink.attempts)==len(set(sink.attempts))==2
            assert app.state.audit.losses==6
        asyncio.run(main())
    """,
        level,
    )
    assert output.count("audit_loss queue_full") == 1
    assert output.count("audit_loss sink_error") == 1
    assert output.count("audit_close pending=0 in_flight_unknown=0 losses_total=6") == 1
    assert "private-marker" not in output


def test_blocked_json_output_does_not_hold_interpreter_open(tmp_path):
    output = run_probe(
        tmp_path,
        """
        original = sys.stdout
        entered = threading.Event()
        release = threading.Event()
        writes = []

        class SlowOutput:
            def write(self, line):
                if "tool.finished" in line:
                    writes.append(threading.get_ident())
                    entered.set()
                    release.wait(4)
                    return len(line)
                return original.write(line)

            def flush(self):
                original.flush()

        def writers():
            return [t for t in threading.enumerate() if t.name == "audit-stdout"]

        async def main():
            app = build(None, observability_log_level="ERROR",
                        observability_audit_drain_timeout_seconds=1)
            sys.stdout = SlowOutput()
            async with app.router.lifespan_context(app):
                assert not (await app.state.mcp.call_tool("probe", {"value": 1})).isError
                async with asyncio.timeout(2):
                    while not entered.is_set():
                        await asyncio.sleep(0.005)
                assert len(writers()) == 1
                for value in range(2, 5):
                    assert not (await app.state.mcp.call_tool("probe", {"value": value})).isError
                assert len(writers()) == 1
                print("closing", time.monotonic(), file=sys.stderr, flush=True)
            print("closed", time.monotonic(), file=sys.stderr, flush=True)
            assert len(writes)==1
            assert app.state.audit.losses==4 and app.state.audit.unconfirmed==1
            assert app.state.metrics.registry.get_sample_value(
                "verify_audit_write_failures_total", {"reason":"in_flight_unknown"})==1
            release.set()
            deadline = time.monotonic() + 3
            while writers() and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
            assert not writers()
            print("released", time.monotonic(), file=sys.stderr, flush=True)

        asyncio.run(main())
    """,
    )
    marks = {
        line.split()[0]: float(line.split()[1])
        for line in output.splitlines()
        if line.startswith(("closing ", "closed ", "released "))
    }
    assert marks["closed"] - marks["closing"] < 2.5
    assert marks["released"] - marks["closed"] < 5
    assert output.count("audit_close pending=3 in_flight_unknown=1 losses_total=4") == 1
