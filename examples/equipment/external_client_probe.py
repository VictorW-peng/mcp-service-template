#!/usr/bin/env python3
"""MCP 2.3.0 client probe used by examples/equipment/verify.py.

Run this file with the explicitly supplied external client interpreter. It only
uses that interpreter's locked dependencies (mcp 2.3.0 / httpx2) and never
imports the service package. It prints one JSON evidence object on success.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import time

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from tests.support.signing import equipment_meta  # noqa: E402


def credentials(**kwargs):
    return equipment_meta(os.environ["MCP_DELEGATION_SECRET"], **kwargs)


PUBLIC_ERROR_CODES = frozenset(
    {
        "UNAUTHENTICATED", "CONFIRMATION_INVALID", "CONFIRMATION_REQUIRED", "OPERATION_CONFLICT",
        "INVALID_ARGUMENT",
        "ACCESS_DENIED",
        "LIMIT_EXCEEDED",
        "CONCURRENCY_EXCEEDED",
        "DEPENDENCY_TIMEOUT",
        "DEPENDENCY_UNAVAILABLE",
        "DEPENDENCY_REJECTED",
        "DEPENDENCY_INVALID_RESPONSE",
        "OUTPUT_TOO_LARGE",
        "BUSINESS_ERROR",
        "INTERNAL_ERROR",
    }
)
EXECUTION_STATES = frozenset({"not_sent", "rejected", "completed", "unknown"})


def _token_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _connect(url: str, token: str, *, read_timeout_seconds: float | None):
    timeout = httpx2.Timeout(read_timeout_seconds or 20.0)
    http = httpx2.AsyncClient(
        headers=_token_headers(token), trust_env=False, timeout=timeout
    )
    return http, Client(
        streamable_http_client(url, http_client=http),
        mode="auto",
        read_timeout_seconds=read_timeout_seconds,
    )


def _decode_result(result) -> dict:
    """Defensive client-side reading for T53.

    Missing metadata, unknown codes, invalid states and missing success data must
    never be classified as a successful result. The caller decides wording; this
    helper only distinguishes a verified success from a degraded failure.
    """
    if bool(result.is_error):
        meta = result.meta if isinstance(result.meta, dict) else {}
        detail = meta.get("app/tool_error")
        degraded = not isinstance(detail, dict)
        code = detail.get("code") if isinstance(detail, dict) else None
        state = detail.get("execution_state") if isinstance(detail, dict) else None
        if code not in PUBLIC_ERROR_CODES:
            code = "UNKNOWN_ERROR_CODE"
            degraded = True
        if state not in EXECUTION_STATES:
            state = "unknown"
            degraded = True
        return {
            "classification": "failure",
            "normalized_code": code,
            "normalized_execution_state": state,
            "degraded": degraded,
        }
    if result.structured_content is None:
        return {
            "classification": "invalid_success",
            "normalized_code": None,
            "normalized_execution_state": None,
            "degraded": True,
        }
    return {
        "classification": "success",
        "normalized_code": None,
        "normalized_execution_state": None,
        "degraded": False,
    }


def _meta_fields(result) -> dict:
    detail = (result.meta or {}).get("app/tool_error")
    assert isinstance(detail, dict), "error result missing app/tool_error metadata"
    return detail


def _assert_error(result, expected_code: str, expected_state: str) -> dict:
    assert result.is_error is True
    assert result.structured_content is None
    assert len(result.content) == 1
    detail = _meta_fields(result)
    assert detail["code"] == expected_code
    assert detail["execution_state"] == expected_state
    assert set(detail) == {"code", "execution_state", "request_id", "business_code"}
    assert isinstance(detail["request_id"], str) and detail["request_id"]
    return detail


async def _standard(
    url: str, token: str, definition_version: str, service_name: str, server_sdk: str
) -> dict:
    client_sdk = importlib.metadata.version("mcp")
    http, client = _connect(url, token, read_timeout_seconds=20.0)
    async with http, client:
        protocol = client.protocol_version
        info = client.server_info
        assert protocol == "2025-11-25"
        assert info.name == service_name
        assert info.version == server_sdk
        assert definition_version == "1.4"

        listing = await client.list_tools()
        tools = {tool.name: tool for tool in listing.tools}
        assert set(tools) == {"status", "alarms","acknowledge_alarm","get_operation_receipt"}
        assert tools["status"].input_schema["additionalProperties"] is False
        assert tools["alarms"].input_schema["additionalProperties"] is False
        assert set(tools["alarms"].output_schema["properties"]) == {
            "items", "count", "total", "truncated", "truncation_reason", "result_meta",
        }

        calls: dict[str, int] = {}

        async def call(name: str, arguments: dict, meta=None):
            calls[name] = calls.get(name, 0) + 1
            return await client.session.call_tool(name, arguments, meta=meta or credentials())

        status = await call("status", {"workshop_id": "W01", "device_id": "A08"})
        assert status.is_error is False and status.content == []
        status_body = status.structured_content
        assert status_body["workshop_id"] == "W01"
        assert status_body["device_id"] == "A08"
        assert status_body["status"] == "主轴温度异常"
        status_meta = status_body["result_meta"]
        assert status_meta["sources"] == [
            {"code": "equipment_mock", "name": "设备监控模拟系统"}
        ]
        assert status_meta["data_time"] is None
        assert status_meta["request_id"]

        alarms = await call("alarms", {"workshop_id": "W01", "device_id": "A08"})
        assert alarms.is_error is False and alarms.content == []
        alarms_body = alarms.structured_content
        assert alarms_body["count"] == 4 and alarms_body["total"] == 4
        assert alarms_body["truncated"] is False
        assert alarms_body["truncation_reason"] is None
        assert alarms_body["items"][0]["alarm_code"] == "TEMP_001"
        assert alarms_body["result_meta"]["request_id"]

        name = "acknowledge_alarm"
        ref = alarms_body["items"][0]["alarm_ref"]
        args = {"workshop_id":"W01", "device_id":"A08", "alarm_ref":ref}
        meta = credentials(tool=name, operation="test-operation", arguments=args)
        written = await call(name, args, meta)
        assert not written.is_error and written.structured_content["acknowledged"] is True
        assert written.structured_content["alarm_ref"] == ref
        _assert_error(await call(name, args, meta), "CONFIRMATION_INVALID", "not_sent")
        receipt = await call("get_operation_receipt", {"operation_id":"test-operation"})
        assert receipt.structured_content["receipt"]["execution_state"] == "completed"

        empty = await call("alarms", {"workshop_id": "W01", "device_id": "B09"})
        assert empty.is_error is False and empty.content == []
        assert empty.structured_content["items"] == []
        assert empty.structured_content["count"] == empty.structured_content["total"] == 0
        assert empty.structured_content["truncated"] is False

        invalid = await call("alarms", {"workshop_id": "W01"})
        invalid_detail = _assert_error(invalid, "INVALID_ARGUMENT", "not_sent")
        assert invalid_detail["business_code"] is None
        assert invalid_detail["request_id"] != status_meta["request_id"]

        denied = await call("alarms", {"workshop_id": "W02", "device_id": "A08"})
        denied_detail = _assert_error(denied, "ACCESS_DENIED", "not_sent")

        async with httpx2.AsyncClient(trust_env=False) as anon:
            missing = await anon.post(url, json={})
            wrong = await anon.post(
                url, json={}, headers={"Authorization": "Bearer wrong-token"}
            )
        assert missing.status_code == 401 and wrong.status_code == 401

    return {
        "suite": "standard",
        "client_sdk": client_sdk,
        "client_python": sys.version.split()[0],
        "protocol_version": protocol,
        "server_info": {"name": info.name, "version": info.version},
        "definition_version": definition_version,
        "tools": sorted(tools),
        "status_result": {
            "is_error": False,
            "content_length": 0,
            "status": status_body["status"],
            "request_id": status_meta["request_id"],
        },
        "alarms_result": {
            "count": alarms_body["count"],
            "total": alarms_body["total"],
            "truncated": alarms_body["truncated"],
            "first_alarm_code": alarms_body["items"][0]["alarm_code"],
            "request_id": alarms_body["result_meta"]["request_id"],
        },
        "empty_result": {
            "count": 0,
            "total": 0,
            "truncated": False,
            "items": 0,
        },
        "invalid_argument": {
            "is_error": True,
            "structured_content": None,
            "code": invalid_detail["code"],
            "execution_state": invalid_detail["execution_state"],
            "business_code": invalid_detail["business_code"],
            "request_id": invalid_detail["request_id"],
        },
        "access_denied": {
            "is_error": True,
            "code": denied_detail["code"],
            "execution_state": denied_detail["execution_state"],
            "request_id": denied_detail["request_id"],
        },
        "auth": {"missing": 401, "wrong": 401},
        "client_call_counts": calls,
    }


async def _faults(url: str, token: str) -> dict:
    http, client = _connect(url, token, read_timeout_seconds=20.0)
    scenarios = {}
    calls: dict[str, int] = {}
    async with http, client:
        for name in (
            "fault_missing_metadata",
            "fault_unknown_code",
            "fault_invalid_state",
            "fault_missing_success",
        ):
            calls[name] = calls.get(name, 0) + 1
            result = await client.session.call_tool(name, {})
            decoded = _decode_result(result)
            assert decoded["classification"] != "success", name
            scenarios[name] = {
                "is_error": bool(result.is_error),
                "has_structured_content": result.structured_content is not None,
                **decoded,
            }
    return {
        "suite": "faults",
        "client_sdk": importlib.metadata.version("mcp"),
        "scenarios": scenarios,
        "client_call_counts": calls,
    }


async def _timeouts(
    url: str,
    token: str,
    *,
    dependency_budget: float,
    agent_budget: float,
    client_timeout: float,
) -> dict:
    http, client = _connect(url, token, read_timeout_seconds=agent_budget)
    calls = {"alarms": 0}
    async with http, client:
        started = time.monotonic()
        async with asyncio.timeout(agent_budget):
            calls["alarms"] += 1
            dependency = await client.session.call_tool(
                "alarms", {"workshop_id": "W01", "device_id": "A08"}, meta=credentials()
            )
        dependency_elapsed = time.monotonic() - started
        assert dependency.is_error is True
        detail = _meta_fields(dependency)
        assert detail["code"] == "DEPENDENCY_TIMEOUT"
        assert detail["execution_state"] == "unknown"
        assert "未知" in dependency.content[0].text
        assert "请勿自动重试" in dependency.content[0].text

        started = time.monotonic()
        try:
            async with asyncio.timeout(client_timeout):
                calls["alarms"] += 1
                await client.session.call_tool(
                    "alarms", {"workshop_id": "W01", "device_id": "A08"}, meta=credentials()
                )
        except TimeoutError:
            client_timeout_result = "TimeoutError"
        else:
            raise AssertionError("client-first timeout did not fire")
        client_elapsed = time.monotonic() - started
        # The session itself must remain usable after a cancelled call.
        alive_listing = await client.list_tools()
        assert len(alive_listing.tools) == 4
        # The timed-out HTTP request is still being processed by the server. Let
        # its eventual response (the server's 8s read timeout) settle before the
        # streamable HTTP transport task group closes; otherwise the transport
        # reports that late response as an unhandled exception group.
        await asyncio.sleep(10)

    return {
        "suite": "timeouts",
        "client_sdk": importlib.metadata.version("mcp"),
        "client_call_counts": calls,
        "dependency_budget_seconds": dependency_budget,
        "agent_budget_seconds": agent_budget,
        "client_timeout_seconds": client_timeout,
        "dependency_timeout": {
            "is_error": True,
            "code": detail["code"],
            "execution_state": detail["execution_state"],
            "elapsed_seconds": round(dependency_elapsed, 2),
            "safe_text_has_unknown_and_no_retry": True,
        },
        "client_timeout": {
            "exception": client_timeout_result,
            "elapsed_seconds": round(client_elapsed, 2),
            "call_result_received": False,
            "client_session_usable_after": True,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.set_defaults(token=os.environ["SECURITY_BEARER_TOKEN"])
    parser.add_argument("--suite", choices=["standard", "faults", "timeouts"], required=True)
    parser.add_argument("--definition-version", default="1.4")
    parser.add_argument("--service-name", default="equipment")
    parser.add_argument("--server-sdk", default="1.30.0")
    parser.add_argument("--dependency-budget", type=float, default=10.0)
    parser.add_argument("--agent-budget", type=float, default=20.0)
    parser.add_argument("--client-timeout", type=float, default=1.0)
    args = parser.parse_args()
    if args.suite == "standard":
        result = asyncio.run(
            _standard(
                args.url,
                args.token,
                args.definition_version,
                args.service_name,
                args.server_sdk,
            )
        )
    elif args.suite == "faults":
        result = asyncio.run(_faults(args.url, args.token))
    else:
        result = asyncio.run(
            _timeouts(
                args.url,
                args.token,
                dependency_budget=args.dependency_budget,
                agent_budget=args.agent_budget,
                client_timeout=args.client_timeout,
            )
        )
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
