"""One application configuration; process environment overrides the selected dotenv."""

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.client_config import DifyFilesConfig, MinioConfig
from app.modules.excel.config import ExcelProcessorSettings
from app.modules.pdf.config import PdfProcessorSettings

SERVICE_ROOT = Path(__file__).resolve().parents[3]


class AppSettings(BaseModel):
    env: Literal["local", "test", "production"] = "local"
    service_name: str = "python-mcp-template"
    service_version: str = "0.1.0"


class ServerSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=18082, ge=1, le=65535)


class McpSettings(BaseModel):
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1:*", "localhost:*"])
    allowed_origins: list[str] = Field(default_factory=list)


class SecuritySettings(BaseModel):
    bearer_token: SecretStr | None = None


class ObservabilitySettings(BaseModel):
    metrics_namespace: str = Field(default="python_mcp_template", pattern=r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
    log_level: str = "INFO"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=None, env_file_encoding="utf-8", env_nested_delimiter="__",
        case_sensitive=False, extra="ignore",
    )
    app: AppSettings = Field(default_factory=AppSettings)
    server: ServerSettings = Field(default_factory=ServerSettings)
    mcp: McpSettings = Field(default_factory=McpSettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    dify_files: DifyFilesConfig = Field(default_factory=DifyFilesConfig)
    minio: MinioConfig = Field(default_factory=MinioConfig)
    excel: ExcelProcessorSettings = Field(default_factory=ExcelProcessorSettings)
    pdf: PdfProcessorSettings = Field(default_factory=PdfProcessorSettings)
    observability: ObservabilitySettings = Field(default_factory=ObservabilitySettings)

    @model_validator(mode="after")
    def require_auth_for_nonlocal_access(self) -> "Settings":
        token = self.security.bearer_token
        authenticated = token is not None and bool(token.get_secret_value().strip())
        if not authenticated and (self.app.env != "local" or self.server.host not in {"127.0.0.1", "localhost", "::1"}):
            raise ValueError("SECURITY__BEARER_TOKEN is required in test/production or for non-loopback binding")
        return self


def load_settings() -> Settings:
    environment = os.environ.get("APP__ENV", "local")
    if environment not in {"local", "test", "production"}:
        raise ValueError("APP__ENV must be local, test or production")
    settings = Settings(_env_file=SERVICE_ROOT / f".env.{environment}")
    if settings.app.env != environment:
        raise ValueError("APP__ENV does not match the selected environment file")
    return settings
