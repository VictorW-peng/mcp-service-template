from app.extensions import ModuleDefinition

from .config import DemoSettings
from .mcp import register_tools

module = ModuleDefinition(name="demo", settings_type=DemoSettings, register_tools=register_tools)
