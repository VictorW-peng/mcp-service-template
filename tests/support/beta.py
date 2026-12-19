from app.extensions import ModuleDefinition


def register_tools(tools, context):
    warehouse = context.resources.provider("shared.warehouse")

    @tools.tool(name="shipping_zone", structured_output=True)
    async def zone() -> str:
        """Return the delivery region."""
        return warehouse().zone


module = ModuleDefinition("beta", register_tools, shared_resources=("shared.warehouse",))
