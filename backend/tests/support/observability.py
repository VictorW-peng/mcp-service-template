"""Shared real-protocol acceptance workload. No registered template tools."""

import asyncio
from collections import Counter
from time import perf_counter

import httpx
from prometheus_client.parser import text_string_to_metric_families

from app.core.application import create_app
from app.core.config import Settings
from app.extensions import (
    BusinessApp,
    ModuleDefinition,
    ToolAccessPolicy,
    ToolMetadata,
    ToolResultPolicy,
    build_result_meta,
    record_write_dispatch,
)
from tests.support.access import SECRET, SOURCE, Answer, Permissions
from tests.support.protocol import client_session, running_server
from tests.support.signing import signed_meta


class Capture:
    def __init__(self, delay=0):
        self.events = []
        self.delay = delay

    async def write(self, event):
        if self.delay:
            await asyncio.sleep(self.delay)
        self.events.append(event)


def register(tools, context):
    @tools.tool(
        metadata=ToolMetadata(read_only=True),
        structured_output=True,
        strict_input=True,
        result=ToolResultPolicy(),
    )
    async def probe(value: int) -> Answer:
        """A safe result, failure or read timeout."""
        await asyncio.sleep(0)
        if value < 0:
            raise TimeoutError("private-marker")
        if value == 0:
            raise RuntimeError("private-marker?sig=private-marker")
        return Answer(value=value, result_meta=build_result_meta(sources=[SOURCE], data_time=None))

    @tools.tool(
        metadata=ToolMetadata(read_only=False, idempotent=True, destructive=False),
        structured_output=True,
        access=ToolAccessPolicy(("read",), Permissions(), True, True),
    )
    def write() -> Answer:
        """A write with uncertain delivery."""
        record_write_dispatch()
        raise TimeoutError("private-marker")


def build(sink, **options):
    return create_app(
        Settings(
            security_bearer_token="protocol-test-token",
            mcp_delegation_secret=SECRET,
            observability_metrics_namespace="verify",
            **options,
        ),
        business=BusinessApp((ModuleDefinition("sample", register),)),
        audit_sink=sink,
    )


def totals(text):
    sums = Counter()
    for family in text_string_to_metric_families(text):
        for sample in family.samples:
            sums[sample.name] += sample.value
    return sums


async def check_batch():
    sink = Capture()
    app = build(sink, observability_log_level="DEBUG")
    requests = []
    proof = signed_meta(
        SECRET, app.title, subject="private-marker", operation="private-marker", tool="write"
    )
    async with httpx.AsyncClient(trust_env=False) as http:
        with running_server(app) as url:
            base = url.removesuffix("/mcp")
            assert (await http.get(base + "/health/readiness")).status_code == 200
            assert (await http.post(url, json={})).status_code == 401
            async with client_session(url, app.title) as session:
                assert len((await session.list_tools()).tools) == 2
                before = totals((await http.get(base + "/metrics")).text)
                for i in range(10):
                    name = "probe" if i < 8 else "write"
                    args = (
                        {"value": 5 - i}
                        if i < 6
                        else {"value": "private-marker"}
                        if i == 6
                        else {"value": -1}
                        if i == 7
                        else {}
                    )
                    meta = {"app/run_id": "R1", "app/invocation_id": f"I{i}"}
                    result = await session.call_tool(
                        name, args, meta=meta | (proof if i == 9 else {})
                    )
                    assert result.isError == (i >= 5)
                    detail = (
                        result.meta["app/tool_error"]
                        if result.isError
                        else result.structuredContent["result_meta"]
                    )
                    requests.append(detail["request_id"])
                text = (await http.get(base + "/metrics")).text
                after = totals(text)
    events = [e for e in sink.events if e.event_type == "tool.finished"]
    assert Counter(e.status for e in events) == dict(
        success=5, failed=2, rejected=1, timeout=1, unknown=1
    )
    assert len(set(requests)) == 10 and requests == [e.request_id for e in events]
    assert all(e.invocation_id == f"I{i}" and e.run_id == "R1" for i, e in enumerate(events))
    for marker in ("private-marker", SECRET, *proof.values(), "protocol-test-token"):
        assert marker not in str(sink.events) + text
    calls, histogram = [
        after[k] - before[k]
        for k in ("verify_tool_calls_total", "verify_tool_call_duration_seconds_count")
    ]
    assert calls == histogram == len(events) == 10 and after["verify_tool_calls_in_progress"] == 0
    assert (
        abs(
            sum(e.duration_ms for e in events) / 1000
            - after["verify_tool_call_duration_seconds_sum"]
        )
        < 1e-6
    )
    return dict(finished=len(events), calls=int(calls), histogram=int(histogram))


async def benchmark(samples, *, baseline=False, slow=False):
    sink = Capture(0.01 if slow else 0)
    if baseline:
        app = create_app(
            Settings(security_bearer_token="protocol-test-token", mcp_delegation_secret=SECRET),
            business=BusinessApp((ModuleDefinition("sample", register),)),
        )
    else:
        app = build(sink, observability_audit_queue_size=16 if slow else 4096)
    times = []
    peak = 0
    with running_server(app) as url:
        async with client_session(url, app.title) as session:
            await session.list_tools()
            for i in range(samples + 20):
                start = perf_counter()
                result = await session.call_tool(
                    "probe", {"value": 1}, meta={"app/run_id": "Run", "app/invocation_id": f"B{i}"}
                )
                elapsed = perf_counter() - start
                assert not result.isError
                if i >= 20:
                    times.append(elapsed * 1000)
                if not baseline:
                    peak = max(peak, app.state.audit.queue.qsize())
    lost = 0 if baseline else app.state.audit.losses
    if not baseline:
        assert len(sink.events) + lost == samples + 20
    return dict(
        samples=samples,
        p95_ms=round(sorted(times)[(95 * samples - 1) // 100], 3),
        peak=peak,
        lost=lost,
    )
