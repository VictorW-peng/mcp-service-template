"""Explicit business registrations on the one FastMCP endpoint."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import re

from mcp.server.fastmcp import FastMCP

from app.core.config import ModuleSettings, Settings, environment_files
from app.core.resources import AppResources


@dataclass(frozen=True)
class Module:
    name: str
    register_tools: Callable[[FastMCP, ModuleSettings, AppResources], None]
    config: type[ModuleSettings] = ModuleSettings


class ServiceMCP(FastMCP):
    """Fail instead of letting FastMCP silently keep the first tool with a given name."""

    def __init__(self, **kwargs):
        self._registered_names = set()
        super().__init__(**kwargs)

    def add_tool(self, fn, name=None, *args, **kwargs):
        key = name or fn.__name__
        if key in self._registered_names:
            raise ValueError(f"duplicate tool: {key}")
        super().add_tool(fn, name, *args, **kwargs)
        self._registered_names.add(key)

    def remove_tool(self, name: str) -> None:
        super().remove_tool(name)
        self._registered_names.discard(name)


def assemble(
    mcp: ServiceMCP,
    modules: Sequence[Module],
    environment: str,
    resources: AppResources,
) -> tuple[str, ...]:
    names = set()
    fields = {name.upper() for name in Settings.model_fields}
    for module in modules:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", module.name):
            raise ValueError(f"invalid module name: {module.name}")
        if module.name in names:
            raise ValueError(f"duplicate module: {module.name}")
        names.add(module.name)
        for field in module.config.model_fields:
            if field.upper() in fields:
                raise ValueError(f"duplicate setting: {field.upper()}")
            fields.add(field.upper())

    for module in modules:
        config = module.config(_env_file=environment_files(environment))
        module.register_tools(mcp, config, resources)
    return tuple(module.name for module in modules)
