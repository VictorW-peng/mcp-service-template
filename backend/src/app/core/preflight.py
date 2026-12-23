"""Validate production configuration and registration without entering the ASGI lifespan."""

import ipaddress
import os
import re
import sys
from urllib.parse import urlsplit


def validate_host(host: str) -> None:
    if ":" in host or re.fullmatch(r"[0-9.]+", host):
        ipaddress.ip_address(host)
        return
    if len(host) > 253 or any(
        not re.fullmatch(r"[a-zA-Z0-9_](?:[a-zA-Z0-9_-]{0,61}[a-zA-Z0-9_])?", part)
        for part in host.rstrip(".").split(".")
    ):
        raise ValueError


def validate_authority(value: str, *, origin: bool = False) -> None:
    # The SDK supports exact hosts/origins and a wildcard port.
    address = value.removesuffix(":*")
    parts = urlsplit(address if origin else "//" + address)
    if (
        (origin and parts.scheme not in {"http", "https"})
        or not parts.hostname
        or parts.username is not None
        or parts.path
        or parts.query
        or parts.fragment
        or parts.port == 0
        or address.endswith(":")
        or any(c.isspace() for c in value)
        or (value.endswith(":*") and parts.port is not None)
    ):
        raise ValueError
    validate_host(parts.hostname)


def main() -> int:
    stage = "APP_ENV"
    try:
        if os.environ.get("APP_ENV") != "production":
            raise ValueError
        stage = "project identity and standard configuration"
        from app.core.config import SERVICE_ROOT, load_settings, nacos_problems
        from app.core.environment import standard_files

        standard_files(SERVICE_ROOT)
        stage = "production settings (SECURITY_BEARER_TOKEN, OBSERVABILITY_METRICS_TOKEN, timeouts)"
        settings = load_settings()
        stage = "SERVER_HOST, MCP_ALLOWED_HOSTS and MCP_ALLOWED_ORIGINS"
        validate_host(settings.server_host)
        if not settings.mcp_allowed_hosts:
            raise ValueError
        for host in settings.mcp_allowed_hosts:
            validate_authority(host)
        for origin in settings.mcp_allowed_origins:
            validate_authority(origin, origin=True)
        stage = "NACOS configuration"
        if nacos_problems(settings):
            raise ValueError
        stage = "business modules, MCP_DELEGATION_SECRET and OBSERVABILITY_AUDIT_HMAC_SECRET"
        from app.core.application import create_app

        create_app(settings)
    except Exception:
        print(f"Preflight failed. Check {stage}.", file=sys.stderr)
        return 1
    print("Production preflight passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
