from pydantic import Field

from app.core.config import ModuleSettings


class DemoSettings(ModuleSettings):
    demo_max_items: int = Field(default=50, ge=1, le=1000)
