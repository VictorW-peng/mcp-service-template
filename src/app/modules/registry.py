"""Edit this list when adding or replacing a business module."""

from app.core.modules import Module
from app.modules.demo.config import DemoSettings
from app.modules.demo.mcp import register_tools

MODULES = (Module("demo", register_tools, DemoSettings),)
