class Warehouse:
    zone = "north"
    open = True

    def __init__(self, events):
        self.events = events
        events.append("create")

    async def start(self):
        self.events.append("start")

    async def close(self):
        self.events.append("close")


def register_shared(resources, events=None):
    resources.register(
        "shared.warehouse",
        factory=lambda: Warehouse(events if events is not None else []),
        required=True,
    )
