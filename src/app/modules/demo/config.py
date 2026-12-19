from pydantic import Field

from app.extensions import ModuleSettings


class DemoSettings(ModuleSettings):
    max_items: int = Field(default=50, ge=1, le=1000)
