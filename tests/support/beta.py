from app.extensions import ModuleDefinition, ToolMetadata


def register_tools(tools, context):
    warehouse = context.resources.provider("shared.warehouse")

    @tools.tool(
        name="shipping_zone",
        metadata=ToolMetadata(read_only=True),
        structured_output=True,
    )
    async def zone() -> str:
        """Return the delivery region."""
        return warehouse().zone


module = ModuleDefinition("beta", register_tools, shared_resources=("shared.warehouse",))
