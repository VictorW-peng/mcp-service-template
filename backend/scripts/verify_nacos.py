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
from jsonschema import Draft202012Validator  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from app.core.config import load_settings  # noqa: E402
from app.core.nacos.client import build_nacos_client  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify a Nacos-registered MCP service")
    parser.add_argument(
        "--env", default=os.environ.get("APP_ENV", "test"), choices=["local", "test", "production"]
    )
    parser.add_argument("--service", default=None, help="MCP service name; defaults to APP_SERVICE_NAME")
    parser.add_argument("--version", required=True, help="Exact definition version")
    parser.add_argument("--tool", required=True, help="Tool name to call")
    parser.add_argument("--args", default="{}", help="Tool arguments as JSON")
    parser.add_argument("--expect", default=None, help="Expected text result")
    parser.add_argument("--path", default="/mcp", help="MCP path on the registered endpoint")
    return parser.parse_args()


def _print_error_detail(result) -> None:
    meta = result.meta if isinstance(result.meta, dict) else None
    detail = meta.get("app/tool_error") if meta else None
    if isinstance(detail, dict):
        print(
            "[失败:call] "
            f"code={detail.get('code')} execution_state={detail.get('execution_state')} "
            f"request_id={detail.get('request_id')} business_code={detail.get('business_code')}",
            file=sys.stderr,
        )
        return
    print("[失败:call] 结论=工具返回错误", file=sys.stderr)


async def verify(args: argparse.Namespace) -> int:
    os.environ["APP_ENV"] = args.env
    settings = load_settings()
    if not settings.nacos_enabled:
        print(
            "[失败:nacos-config] NACOS_ENABLED=false；请选择 test/production 环境或先启用注册。",
            file=sys.stderr,
        )
        return 2
    service = args.service or settings.app_service_name
    client = build_nacos_client(settings)
    try:
        definition = await client.get_mcp_server(service, args.version)
        if definition is None:
            print(f"[失败:nacos-discovery] 未找到 {service} 版本 {args.version}", file=sys.stderr)
            return 3
        names = [tool.name for tool in definition.tools]
        print(f"[发现] 服务={service} 版本={definition.version} 工具数={len(names)}")
        if args.tool not in names:
            print(f"[失败:nacos-discovery] 已发现版本不包含工具 {args.tool}", file=sys.stderr)
            return 4
        if not definition.endpoints:
            print(f"[失败:nacos-discovery] 版本 {args.version} 没有在线端点", file=sys.stderr)
            return 5
        endpoint = definition.endpoints[0]
        url = f"http://{endpoint.address}:{endpoint.port}{args.path}"
        print("[端点] 阶段=选择端点 结论=通过")
        headers = {}
        if settings.bearer_token_value:
            headers["Authorization"] = f"Bearer {settings.bearer_token_value}"
        arguments = json.loads(args.args)
        async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=15) as http_client:
            async with streamable_http_client(url, http_client=http_client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    print("[连接] 阶段=initialize 结论=通过")
                    listing = await session.list_tools()
                    remote = {tool.name for tool in listing.tools}
                    if args.tool not in remote:
                        print("[失败:connect] 实际端点不包含所请求的工具", file=sys.stderr)
                        return 6
                    tool_spec = next(tool for tool in listing.tools if tool.name == args.tool)
                    result = await session.call_tool(args.tool, arguments)
        if result.isError:
            _print_error_detail(result)
            return 7
        structured = result.structuredContent
        if tool_spec.outputSchema is not None:
            if structured is None:
                print("[失败:call] 结论=缺少结构化结果", file=sys.stderr)
                return 8
            if list(Draft202012Validator(tool_spec.outputSchema).iter_errors(structured)):
                print("[失败:call] 结论=结构化结果不符合输出契约", file=sys.stderr)
                return 8
        text = "".join(getattr(item, "text", "") for item in result.content).strip()
        if args.expect is not None and text != args.expect:
            print("[失败:call] 结论=文本期望不一致", file=sys.stderr)
            return 8
        request_id = None
        if isinstance(structured, dict):
            meta = structured.get("result_meta")
            if isinstance(meta, dict):
                request_id = meta.get("request_id")
        print(
            "[通过] 阶段=调用 结论=通过"
            + (f" request_id={request_id}" if request_id else "")
        )
        return 0
    finally:
        await client.shutdown()


def main() -> int:
    args = parse_args()
    try:
        return asyncio.run(verify(args))
    except json.JSONDecodeError:
        print("[失败:args] 阶段=参数解析 结论=--args 不是合法 JSON", file=sys.stderr)
        return 2
    except Exception:
        print("[失败:verify] 阶段=验证流程 结论=未预期异常", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
