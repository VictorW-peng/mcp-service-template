from app.extensions import ModuleDefinition, ModuleSettings, ToolMetadata


class StockSettings(ModuleSettings):
    limit: int = 2


def register_tools(tools, context):
    warehouse = context.resources.provider("shared.warehouse")

    @tools.tool(metadata=ToolMetadata(read_only=True))
    def available(count: int) -> bool:
        """Check an item count."""
        return count <= context.settings.limit and warehouse().open


module = ModuleDefinition(
    "alpha", register_tools, StockSettings, shared_resources=("shared.warehouse",)
)
