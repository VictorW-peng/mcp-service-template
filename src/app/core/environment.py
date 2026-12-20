"""Standard dotenv contract shared with the offline initializer (stdlib only)."""

import re
from dataclasses import dataclass
from pathlib import Path

ENVIRONMENTS = ("local", "test", "production")


# Keep the offline contract usable before Pydantic is installed. The settings test checks parity.
FRAMEWORK_KEYS = frozenset(
    """
    APP_ENV APP_SERVICE_NAME APP_SERVICE_VERSION SERVER_HOST SERVER_PORT
    MCP_DELEGATION_SECRET MCP_DELEGATION_ISSUER MCP_DELEGATION_MAX_TTL_SECONDS
    MCP_CONFIRMATION_MAX_TTL_SECONDS MCP_ACCESS_CLOCK_SKEW_SECONDS
    SECURITY_BEARER_TOKEN MCP_ALLOWED_HOSTS MCP_ALLOWED_ORIGINS
    OBSERVABILITY_LOG_FORMAT
    OBSERVABILITY_AUDIT_INCLUDE_START
    OBSERVABILITY_AUDIT_HMAC_SECRET
    OBSERVABILITY_AUDIT_HMAC_KEY_ID
    OBSERVABILITY_AUDIT_QUEUE_SIZE
    OBSERVABILITY_AUDIT_DRAIN_TIMEOUT_SECONDS
    OBSERVABILITY_METRICS_ENABLED
    OBSERVABILITY_METRICS_TOKEN
    OBSERVABILITY_PROPAGATE_CORRELATION
    OBSERVABILITY_LOG_LEVEL OBSERVABILITY_METRICS_NAMESPACE
    MCP_DEPENDENCY_TIMEOUT_SECONDS MCP_HTTP_CONNECT_TIMEOUT_SECONDS MCP_HTTP_READ_TIMEOUT_SECONDS
    MCP_HTTP_MAX_CONCURRENCY MCP_ASYNC_MAX_CONCURRENCY MCP_BLOCKING_MAX_WORKERS
    MCP_QUEUE_MAX_SIZE MCP_QUEUE_TIMEOUT_MS MCP_QUERY_MAX_ROWS
    MCP_HTTP_MAX_RESPONSE_BYTES MCP_MAX_OUTPUT_BYTES MCP_SHUTDOWN_TIMEOUT_SECONDS
    NACOS_ENABLED NACOS_SERVER_ADDR NACOS_NAMESPACE NACOS_USERNAME NACOS_PASSWORD
    NACOS_PUBLIC_HOST NACOS_PUBLIC_PORT NACOS_REQUIRED NACOS_TIMEOUT_SECONDS
""".split()
)
CREDENTIAL_KEYS = {
    "OBSERVABILITY_AUDIT_HMAC_SECRET",
    "OBSERVABILITY_METRICS_TOKEN",
    "MCP_DELEGATION_SECRET",
    "SECURITY_BEARER_TOKEN",
    "NACOS_USERNAME",
    "NACOS_PASSWORD",
}


@dataclass(frozen=True)
class StandardFile:
    environment: str
    path: Path
    text: str
    values: dict[str, str]


def standard_files(root: Path, expected: set[str] | None = None) -> list[StandardFile]:
    files = []
    for environment in ENVIRONMENTS:
        path = root / f".env.{environment}"
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected regular file: {path.name}")
        text = path.read_bytes().decode("utf-8")
        lines = text.splitlines()
        values = {}
        for index, line in enumerate(lines):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep or not re.fullmatch("[A-Z][A-Z0-9_]*", key):
                raise ValueError(f"{path.name} line {index + 1}: invalid assignment")
            if key in values:
                raise ValueError(f"{path.name}: duplicate {key}")
            comment = lines[index - 1] if index else ""
            if not (re.match(r"#.*[一-鿿]", comment) and "单位" in comment and "敏感" in comment):
                raise ValueError(f"{path.name}: {key} requires Chinese usage, unit and sensitivity")
            values[key] = value.strip().strip("'\"")
            if (key in CREDENTIAL_KEYS or "非敏感" not in comment) and values[key]:
                raise ValueError(f"{path.name}: inject {key} outside standard files")
        if values.get("APP_ENV") != environment:
            raise ValueError(f"{path.name}: invalid APP_ENV")
        if expected is None:
            expected = set(values) | FRAMEWORK_KEYS
        if diff := expected.symmetric_difference(values):
            raise ValueError(f"{path.name}: unexpected or missing keys: {', '.join(sorted(diff))}")
        files.append(StandardFile(environment, path, text, values))
    return files
