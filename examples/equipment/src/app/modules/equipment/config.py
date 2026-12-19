"""Environment-specific settings for the optional equipment example."""

from typing import Literal

from pydantic import Field, SecretStr, field_validator

from app.extensions import ModuleSettings


class EquipmentSettings(ModuleSettings):
    source: Literal["http", "async_sdk", "sync_sdk", "query"] = "http"
    http_mock_enabled: bool = False
    base_url: str = ""
    api_token: SecretStr | None = None
    timeout_seconds: float | None = Field(default=None, gt=0, le=60, allow_inf_nan=False)
    max_rows: int | None = Field(default=None, ge=1, le=1000)

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        return value.strip()

    @property
    def api_token_value(self) -> str | None:
        if self.api_token is None:
            return None
        value = self.api_token.get_secret_value().strip()
        return value or None
