"""One flat application configuration; each field maps 1:1 to an environment variable."""

import fnmatch
import os
import re
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parents[3]

with (SERVICE_ROOT / "pyproject.toml").open("rb") as project_file:
    PROJECT = tomllib.load(project_file)["project"]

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
    )


class Settings(ModuleSettings):
    """Service configuration. Module-specific fields live with the business code."""

    app_env: Literal["local", "test", "production"] = "local"
    app_service_name: str = Field(default=PROJECT["name"], pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$")
    app_service_version: str = Field(default=PROJECT["version"], min_length=1, pattern=r"^\S+$")

    server_host: str = "127.0.0.1"
    server_port: int = Field(default=18082, ge=1, le=65535)

    mcp_allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1:*", "localhost:*"])
    mcp_allowed_origins: list[str] = Field(default_factory=list)

    security_bearer_token: SecretStr | None = None

    observability_log_level: str = "INFO"
    observability_metrics_namespace: str = Field(
        default_factory=lambda data: re.sub(r"^(?=\d)|[.-]", "_", data["app_service_name"]),
        pattern=r"^[a-zA-Z_:][a-zA-Z0-9_:]*$"
    )

    nacos_enabled: bool = False
    nacos_server_addr: str = ""
    nacos_namespace: str = "public"
    nacos_username: str = ""
    nacos_password: SecretStr | None = None
    nacos_public_host: str = ""
    nacos_public_port: int | None = Field(default=None, ge=1, le=65535)
    nacos_required: bool = False
    nacos_timeout_seconds: float = Field(default=5.0, gt=0)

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
        advertised_host = self.nacos_public_host.strip().lower()
        # A loopback host is rejected by nacos_problems() with a dedicated message.
        if self.nacos_enabled and advertised_host and not is_loopback(advertised_host):
            advertised = f"{advertised_host}:{self.nacos_endpoint_port}"
            if not any(
                fnmatch.fnmatchcase(advertised, pattern.lower())
                for pattern in self.mcp_allowed_hosts
            ):
                raise ValueError(
                    f"MCP_ALLOWED_HOSTS must cover the registered endpoint {advertised}; "
                    "add the host:port pattern or fix NACOS_PUBLIC_HOST / NACOS_PUBLIC_PORT"
                )
        return self


def environment_files(environment: str) -> tuple[Path, Path]:
    return SERVICE_ROOT / f".env.{environment}", SERVICE_ROOT / f".env.{environment}.local"


def load_settings() -> Settings:
    environment = os.environ.get("APP_ENV", "local")
    if environment not in {"local", "test", "production"}:
        raise ValueError("APP_ENV must be local, test or production")
    # ".env.<env>.local" is gitignored and holds real addresses or credentials for one host.
    settings = Settings(_env_file=environment_files(environment))
    if settings.app_env != environment:
        raise ValueError("APP_ENV does not match the selected environment file")
    return settings
