"""One flat application configuration; each field maps 1:1 to an environment variable."""

import fnmatch
import os
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError
from dotenv import dotenv_values

from app.core.execution.policy import ExecutionPolicy
from app.core.identity import metrics_namespace, project_identity
from app.core.results.policy import ResultPolicy

SERVICE_ROOT = Path(__file__).resolve().parents[3]

PROJECT = project_identity(SERVICE_ROOT)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def is_loopback(host: str) -> bool:
    return host.strip().lower() in LOOPBACK_HOSTS


def nacos_problems(settings: "Settings") -> list[str]:
    """Return configuration problems that block registration, in a stable order."""
    if not settings.nacos_enabled:
        return []
    problems = []
    for name, value in (
        ("NACOS_SERVER_ADDR", settings.nacos_server_addr),
        ("NACOS_USERNAME", settings.nacos_username),
        ("NACOS_PASSWORD", settings.nacos_password_value),
        ("NACOS_PUBLIC_HOST", settings.nacos_public_host),
    ):
        if not value.strip():
            problems.append(f"缺少 {name}")
    if is_loopback(settings.nacos_public_host):
        problems.append("NACOS_PUBLIC_HOST 不能是回环地址")
    return problems


class ModuleSettings(BaseSettings):
    """Every setting is one environment variable with the same name in upper case."""

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        case_sensitive=False,
        extra="ignore",
        dotenv_filtering="only_existing",
        hide_input_in_errors=True,
    )


class Settings(ModuleSettings):
    """Service configuration. Module-specific fields live with the business code."""

    app_env: Literal["local", "test", "production"] = "local"
    app_service_name: str = Field(
        default=PROJECT["name"], max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$"
    )
    app_service_version: str = Field(
        default=PROJECT["version"], min_length=1, max_length=128, pattern=r"^\S+$"
    )

    server_host: str = "127.0.0.1"
    server_port: int = Field(default=18082, ge=1, le=65535)

    mcp_allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1:*", "localhost:*"])
    mcp_allowed_origins: list[str] = Field(default_factory=list)

    mcp_delegation_secret: SecretStr | None = None
    mcp_delegation_issuer: str = Field(
        default="agent-service-template", max_length=128, pattern=r"^\S+$"
    )
    mcp_delegation_max_ttl_seconds: int = Field(default=300, ge=1, le=3600)
    mcp_confirmation_max_ttl_seconds: int = Field(default=300, ge=1, le=3600)
    mcp_access_clock_skew_seconds: int = Field(default=30, ge=0, le=300)

    @field_validator("mcp_delegation_secret")
    @classmethod
    def validate_secret(cls, value):
        if value is not None and len(value.get_secret_value().strip()) < 32:
            raise ValueError("MCP_DELEGATION_SECRET")
        return value

    security_bearer_token: SecretStr | None = None

    observability_log_format: Literal["text", "json"] = Field(
        default_factory=lambda data: "text" if data.get("app_env") == "local" else "json"
    )
    observability_audit_include_start: bool = False
    observability_audit_hmac_secret: SecretStr | None = None
    observability_audit_hmac_key_id: str = Field(
        default="v1", pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$"
    )
    observability_audit_queue_size: int = Field(default=4096, ge=1, le=65536)
    observability_audit_drain_timeout_seconds: float = Field(
        default=5, ge=1, le=60, allow_inf_nan=False
    )
    observability_metrics_enabled: bool = True
    observability_metrics_token: SecretStr | None = None
    observability_propagate_correlation: bool = False
    observability_log_level: str = "INFO"
    observability_metrics_namespace: str = Field(
        default_factory=lambda data: metrics_namespace(data["app_service_name"]),
        pattern=r"^[a-zA-Z_:][a-zA-Z0-9_:]*$",
    )

    mcp_dependency_timeout_seconds: float = Field(default=10.0, gt=0, le=60, allow_inf_nan=False)
    mcp_http_connect_timeout_seconds: float = Field(default=3.0, gt=0, allow_inf_nan=False)
    mcp_http_read_timeout_seconds: float = Field(default=8.0, gt=0, allow_inf_nan=False)
    mcp_http_max_concurrency: int = Field(default=20, ge=1, le=100)
    mcp_async_max_concurrency: int = Field(default=20, ge=1, le=100)
    mcp_blocking_max_workers: int = Field(default=4, ge=1, le=32)
    mcp_queue_max_size: int = Field(default=20, ge=0)
    mcp_queue_timeout_ms: int = Field(default=500, ge=0)
    mcp_query_max_rows: int = Field(default=100, ge=1, le=1000)
    mcp_http_max_response_bytes: int = Field(default=2 * 1024 * 1024, ge=1, le=10 * 1024 * 1024)
    mcp_max_output_bytes: int = Field(default=65536, ge=1, le=1048576)
    mcp_shutdown_timeout_seconds: float = Field(default=15.0, gt=0, allow_inf_nan=False)

    nacos_enabled: bool = False
    nacos_server_addr: str = ""
    nacos_namespace: str = "public"
    nacos_username: str = ""
    nacos_password: SecretStr | None = None
    nacos_public_host: str = ""
    nacos_public_port: int | None = Field(default=None, ge=1, le=65535)
    nacos_required: bool = False
    nacos_timeout_seconds: float = Field(default=5.0, gt=0)

    @field_validator("mcp_max_output_bytes", "observability_audit_queue_size", mode="before")
    @classmethod
    def parse_integer_limit(cls, value, info):
        if isinstance(value, bool):
            raise ValueError(f"{info.field_name.upper()} must be an integer")
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            text = value.strip()
            if text.isdigit():
                return int(text)
        raise ValueError(f"{info.field_name.upper()} must be a losslessly parsed integer")

    @property
    def bearer_token_value(self) -> str | None:
        token = self.security_bearer_token
        if token is None or not token.get_secret_value().strip():
            return None
        return token.get_secret_value()

    @property
    def nacos_password_value(self) -> str:
        return self.nacos_password.get_secret_value() if self.nacos_password else ""

    @property
    def nacos_endpoint_port(self) -> int:
        """Port advertised to Nacos: PUBLIC_PORT when set, otherwise the listening port."""
        return self.nacos_public_port or self.server_port

    @model_validator(mode="after")
    def enforce_access_rules(self) -> "Settings":
        if self.bearer_token_value is None and (
            self.app_env != "local" or self.server_host not in LOOPBACK_HOSTS
        ):
            raise ValueError(
                "SECURITY_BEARER_TOKEN is required in test/production or for non-loopback binding"
            )
        token = self.observability_metrics_token
        if (
            self.observability_metrics_enabled
            and token is None
            and (self.app_env != "local" or not is_loopback(self.server_host))
        ):
            raise ValueError("OBSERVABILITY_METRICS_TOKEN required")
        if token is not None and (
            not token.get_secret_value().strip()
            or token in (self.security_bearer_token, self.mcp_delegation_secret)
        ):
            raise ValueError("OBSERVABILITY_METRICS_TOKEN must be independent")
        secret = self.observability_audit_hmac_secret
        if secret is not None and (
            len(secret.get_secret_value().strip()) < 32
            or secret in (token, self.security_bearer_token, self.mcp_delegation_secret)
        ):
            raise ValueError(
                "OBSERVABILITY_AUDIT_HMAC_SECRET must be independent and at least 32 characters"
            )
        advertised_host = self.nacos_public_host.strip().lower()
        # A loopback host is rejected by nacos_problems() with a dedicated message.
        if self.nacos_enabled and advertised_host and not is_loopback(advertised_host):
            advertised = f"{advertised_host}:{self.nacos_endpoint_port}"
            if not any(
                fnmatch.fnmatchcase(advertised, pattern.lower())
                for pattern in self.mcp_allowed_hosts
            ):
                raise ValueError(
                    "MCP_ALLOWED_HOSTS must cover the registered endpoint; "
                    "add the host:port pattern or fix NACOS_PUBLIC_HOST / NACOS_PUBLIC_PORT"
                )
        return self


def build_execution_policy(settings: "Settings") -> ExecutionPolicy:
    """Translate the validated flat settings into the immutable execution contract."""
    return ExecutionPolicy(
        timeout_seconds=settings.mcp_dependency_timeout_seconds,
        http_connect_timeout_seconds=settings.mcp_http_connect_timeout_seconds,
        http_read_timeout_seconds=settings.mcp_http_read_timeout_seconds,
        http_max_concurrency=settings.mcp_http_max_concurrency,
        async_max_concurrency=settings.mcp_async_max_concurrency,
        blocking_max_workers=settings.mcp_blocking_max_workers,
        queue_max_size=settings.mcp_queue_max_size,
        queue_timeout_ms=settings.mcp_queue_timeout_ms,
        query_max_rows=settings.mcp_query_max_rows,
        http_max_response_bytes=settings.mcp_http_max_response_bytes,
    )


def build_result_policy(settings: "Settings") -> ResultPolicy:
    """Translate the validated output-size setting into the immutable result policy."""
    return ResultPolicy(max_output_bytes=settings.mcp_max_output_bytes)


def environment_files(environment: str) -> tuple[Path, Path]:
    return SERVICE_ROOT / f".env.{environment}", SERVICE_ROOT / f".env.{environment}.local"


def read_settings[T: ModuleSettings](model: type[T], environment: str, prefix: str = "") -> T:
    files = environment_files(environment)
    try:
        return model(_env_file=files, _env_prefix=prefix)
    except ValidationError as exc:
        fields = {prefix + str(e["loc"][0]).upper() for e in exc.errors() if e["loc"]}
        if fields:
            raise ValueError(f"Invalid configuration: {', '.join(sorted(fields))}") from None
        if model is Settings:
            raise  # Framework validators report only field names and the violated rule.
        raise ValueError(f"Invalid configuration for {prefix}") from None
    except SettingsError:
        raise ValueError(f"Invalid configuration for {prefix or 'service'}") from None


def load_settings() -> Settings:
    environment = os.environ.get("APP_ENV", "local")
    if environment not in {"local", "test", "production"}:
        raise ValueError("APP_ENV must be local, test or production")
    for path in environment_files(environment):
        selected = dotenv_values(path).get("APP_ENV", environment)
        if selected != environment:
            raise ValueError("APP_ENV does not match the selected environment file")
    settings = read_settings(Settings, environment)
    if settings.app_env != environment:
        raise ValueError("APP_ENV does not match the selected environment file")
    return settings
