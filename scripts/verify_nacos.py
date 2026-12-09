"""Verify one Nacos MCP version end to end: discover, connect, list and call."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import httpx  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from app.core.config import load_settings  # noqa: E402
from app.core.nacos.client import build_nacos_client  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify a Nacos-registered MCP service")
    parser.add_argument("--env", default=os.environ.get("APP__ENV", "test"), choices=["local", "test", "production"])
    parser.add_argument("--service", default=None, help="MCP service name; defaults to APP__SERVICE_NAME")
    parser.add_argument("--version", required=True, help="Exact definition version")
    parser.add_argument("--tool", required=True, help="Tool name to call")
    parser.add_argument("--args", default="{}", help="Tool arguments as JSON")
    parser.add_argument("--expect", default=None, help="Expected text result")
    parser.add_argument("--path", default="/mcp", help="MCP path on the registered endpoint")
    return parser.parse_args()


async def verify(args: argparse.Namespace) -> int:
    os.environ["APP__ENV"] = args.env
    settings = load_settings()
    if not settings.nacos.enabled:
        print("[失败:nacos-config] NACOS__ENABLED=false；请选择 test/production 环境或先启用注册。", file=sys.stderr)
        return 2
    service = args.service or settings.app.service_name
    client = build_nacos_client(settings.nacos)
    try:
        definition = await client.get_mcp_server(service, args.version)
        if definition is None:
            print(f"[失败:nacos-discovery] 未找到 {service} 版本 {args.version}", file=sys.stderr)
            return 3
        names = [tool.name for tool in definition.tools]
        print(f"[发现] {service} {definition.version} 协议={definition.protocol} 工具={names}")
        if args.tool not in names:
            print(f"[失败:nacos-discovery] 版本 {args.version} 不包含工具 {args.tool}", file=sys.stderr)
            return 4
        if not definition.endpoints:
            print(f"[失败:nacos-discovery] 版本 {args.version} 没有在线端点", file=sys.stderr)
            return 5
        endpoint = definition.endpoints[0]
        url = f"http://{endpoint.address}:{endpoint.port}{args.path}"
        print(f"[端点] {url}")
        headers = {}
        if settings.security.bearer_token:
            headers["Authorization"] = f"Bearer {settings.security.bearer_token.get_secret_value()}"
        arguments = json.loads(args.args)
        async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=15) as http_client:
            async with streamable_http_client(url, http_client=http_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listing = await session.list_tools()
                    remote = {tool.name for tool in listing.tools}
                    if args.tool not in remote:
                        print(f"[失败:connect] 实际端点不包含工具 {args.tool}，实际={sorted(remote)}", file=sys.stderr)
                        return 6
                    result = await session.call_tool(args.tool, arguments)
        if result.isError:
            print(f"[失败:call] {result.content}", file=sys.stderr)
            return 7
        text = "".join(getattr(item, "text", "") for item in result.content).strip()
        print(f"[调用] {args.tool}({arguments}) => {text}")
        if args.expect is not None and text != args.expect:
            print(f"[失败:call] 期望 {args.expect!r}，实际 {text!r}", file=sys.stderr)
            return 8
        print("[通过] Nacos 发现、连接与调用一致。")
        return 0
    finally:
        await client.shutdown()


def main() -> int:
    args = parse_args()
    try:
        return asyncio.run(verify(args))
    except json.JSONDecodeError as exc:
        print(f"[失败:args] --args 不是合法 JSON：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
