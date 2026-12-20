from app.extensions import ModuleDefinition

from .config import EquipmentSettings
from .operations import EquipmentAccess
from .mcp import register_tools
from .resources import register_resources

module = ModuleDefinition(
    name="equipment",
    settings_type=EquipmentSettings,
    register_tools=register_tools,
    register_resources=register_resources,
    receipt_provider=EquipmentAccess,
)
