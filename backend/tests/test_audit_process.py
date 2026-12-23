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


@pytest.mark.parametrize("drain", [1, 5, 6])
def test_blocked_pipe_distinguishes_in_flight_from_unstarted(tmp_path, drain):
    output = run_probe(
        tmp_path,
        """
        import json, os

        read_fd, write_fd = os.pipe()
        original = os.dup(1)
        os.set_blocking(write_fd, False)
        for size in (4096, 1):
            try:
                while True:
                    os.write(write_fd, b"x" * size)
            except BlockingIOError:
                pass
        os.set_blocking(write_fd, True)
        os.dup2(write_fd, 1)
        os.close(write_fd)

        entered = threading.Event()
        write = os.write
        def signal_start(fd, data):
            if fd == 1 and b"tool.finished" in bytes(data):
                entered.set()
            return write(fd, data)
        os.write = signal_start

        async def main():
            drain = int(sys.argv[1])
            options = {} if drain == 5 else {"observability_audit_drain_timeout_seconds": drain}
            app = build(None, observability_log_level="ERROR", **options)
            ids = []
            async with app.router.lifespan_context(app):
                for i in range(1, 4):
                    result = await app.state.mcp.call_tool("probe", {"value": i})
                    assert not result.isError
                    ids.append(result.structuredContent["result_meta"]["request_id"])
                async with asyncio.timeout(2):
                    while not entered.is_set():
                        await asyncio.sleep(0.005)
                # At the default drain, the single-write deadline must fire first.
                await asyncio.sleep(0.1)
                start = time.monotonic()
            assert time.monotonic() - start < drain + 1

            # Release the pipe only after the shutdown summary has been produced.
            os.set_blocking(read_fd, False)
            data = bytearray()
            async with asyncio.timeout(2):
                while True:
                    writing = any(t.name == "audit-stdout" for t in threading.enumerate())
                    try:
                        data.extend(os.read(read_fd, 65536))
                    except BlockingIOError:
                        if not writing:
                            break
                        await asyncio.sleep(0.01)
            os.dup2(original, 1)
            os.close(original)
            os.close(read_fd)
            lines = data.lstrip(b"x").splitlines()
            assert [json.loads(line)["request_id"] for line in lines] == ids[:1]
            assert app.state.audit.losses == 3
            sample = app.state.metrics.registry.get_sample_value
            assert sample("verify_audit_write_failures_total", {"reason":"in_flight_unknown"}) == 1
            assert not sample("verify_audit_write_failures_total", {"reason":"timeout"})
            assert sample("verify_audit_events_dropped_total",
                          {"reason":"shutdown","event_type":"tool.finished"}) == 2
        asyncio.run(main())
        """,
        str(drain),
    )
    assert output.count("audit_close pending=2 in_flight_unknown=1 losses_total=3") == 1


def test_timed_out_writer_recovers_and_drains_in_order(tmp_path):
    output = run_probe(
        tmp_path,
        """
        import json

        release = threading.Event()
        writes = []

        class SlowOutput:
            def write(self, line):
                if "tool.finished" in line:
                    writes.append(json.loads(line)["request_id"])
                    release.wait(9)
                return len(line)

            def flush(self):
                pass

        async def main():
            app = build(None, observability_log_level="ERROR")
            sys.stdout = SlowOutput()
            ids = []
            async with app.router.lifespan_context(app):
                for value in (1, 2, 3):
                    result = await app.state.mcp.call_tool("probe", {"value": value})
                    ids.append(result.structuredContent["result_meta"]["request_id"])
                async with asyncio.timeout(7):
                    while not app.state.audit.unconfirmed:
                        await asyncio.sleep(0.01)
                assert writes == ids[:1]
                assert app.state.audit.queue.qsize() == 2
                release.set()
                await asyncio.wait_for(app.state.audit.queue.join(), 2)
                assert writes == ids
                assert app.state.audit.losses == 1

        asyncio.run(main())
        """,
    )
    assert output.count("audit_close pending=0 in_flight_unknown=0 losses_total=1") == 1


@pytest.mark.parametrize("drain, count, timeouts", [(1, 1, 0), (5, 3, 1), (6, 3, 1)])
def test_shutdown_before_writer_picks_up_first_event(tmp_path, drain, count, timeouts):
    output = run_probe(
        tmp_path,
        """
        from app.observability.audit import JsonLogAuditSink

        entered = threading.Event()
        release = threading.Event()
        stopped = threading.Event()

        class PausedWriter(JsonLogAuditSink):
            def _run(self):
                entered.set()
                release.wait()
                super()._run()
                stopped.set()

        async def main():
            drain, count, timeouts = map(int, sys.argv[1:])
            options = {} if drain == 5 else {"observability_audit_drain_timeout_seconds": drain}
            sink = PausedWriter()
            app = build(sink, observability_log_level="ERROR", **options)
            audit = app.state.audit
            async with app.router.lifespan_context(app):
                for value in range(1, count + 1):
                    assert not (await app.state.mcp.call_tool("probe", {"value": value})).isError
                async with asyncio.timeout(2):
                    while not entered.is_set() or audit.queue.qsize() != count - 1:
                        await asyncio.sleep(0.01)
                # Let the first 5 s write deadline precede the default drain deadline.
                await asyncio.sleep(0.15)
                start = time.monotonic()
            assert time.monotonic() - start < drain + 1
            assert audit.queue.empty() and audit.losses == count and audit.unconfirmed == 0
            await asyncio.wait_for(audit.queue.join(), 1)
            assert sink._work.empty()
            release.set()
            assert stopped.wait(2)
            sink._writer.join(1)
            assert not sink._writer.is_alive()
            sample = app.state.metrics.registry.get_sample_value
            assert sample("verify_audit_queue_size") == 0
            assert not sample("verify_audit_write_failures_total", {"reason":"in_flight_unknown"})
            assert not sample("verify_audit_write_failures_total", {"reason":"sink_error"})
            assert (sample("verify_audit_write_failures_total", {"reason":"timeout"}) or 0) == timeouts
            assert sample("verify_audit_events_dropped_total",
                          {"reason":"shutdown","event_type":"tool.finished"}) == count - timeouts

        asyncio.run(main())
        """,
        str(drain),
        str(count),
        str(timeouts),
    )
    assert "tool.finished" not in output
    assert output.count("audit_close ") == 1
    assert (
        f"audit_close pending={count - timeouts} in_flight_unknown=0 losses_total={count}" in output
    )


def test_repeated_timeouts_before_pickup_allow_recovery(tmp_path):
    output = run_probe(
        tmp_path,
        """
        from app.observability.models import ToolStarted

        release = threading.Event()
        run = threading.Thread.run
        def pause_writer(thread):
            if thread.name == "audit-stdout":
                release.wait()
            run(thread)
        threading.Thread.run = pause_writer

        async def main():
            app = build(None, observability_log_level="ERROR")
            async with app.router.lifespan_context(app):
                sink = app.state.audit.sink
                # Expire at the first await after enqueue, without waiting 5 s per attempt.
                for i in range(5):
                    try:
                        async with asyncio.timeout(0):
                            await sink.write(ToolStarted.model_construct(request_id=f"expired-{i}"))
                    except TimeoutError:
                        continue
                    raise AssertionError("expected timeout")
                release.set()
                result = await app.state.mcp.call_tool("probe", {"value": 1})
                assert not result.isError
                await asyncio.wait_for(app.state.audit.queue.join(), 2)
                assert app.state.audit.losses == 0
            sink._writer.join(1)
            assert not sink._writer.is_alive()

        asyncio.run(main())
        """,
    )
    assert "expired-" not in output
    assert output.count("tool.finished") == 1
