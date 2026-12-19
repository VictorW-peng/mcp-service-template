"""Ordered business declarations, validated before any tool registration."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from mcp.server.fastmcp import FastMCP

from app.core.config import ModuleSettings, Settings, read_settings
from app.core.resources import AppResources, ResourceAccess, ResourceRegistry
from app.core.tools import ToolRegistry

T = TypeVar("T", bound=ModuleSettings)


class DuplicateModuleError(ValueError):
    pass


@dataclass(frozen=True)
class ModuleContext(Generic[T]):
    module_name: str
    settings: T
    resources: ResourceAccess


@dataclass(frozen=True)
class ModuleDefinition(Generic[T]):
    name: str
    register_tools: Callable[[ToolRegistry, ModuleContext[T]], None]
    settings_type: type[T] | None = None
    register_resources: Callable[[ResourceRegistry, T], None] | None = None
    shared_resources: tuple[str, ...] = ()


@dataclass(frozen=True)
class BusinessApp:
    modules: tuple[ModuleDefinition[Any], ...] = ()
    register_shared_resources: Callable[[ResourceRegistry], None] | None = None


def configuration_keys(business: BusinessApp) -> set[str]:
    names = set()
    owners = {field.upper(): field for field in Settings.model_fields}
    reserved = {key.split("_")[0].lower() for key in owners} | {"shared"}
    for module in business.modules:
        if (
            not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", module.name)
            or module.name.split("_")[0] in reserved
        ):
            raise ValueError(f"invalid or reserved module name: {module.name}")
        if module.name in names:
            raise DuplicateModuleError(f"duplicate module: {module.name}")
        names.add(module.name)
        model = module.settings_type or ModuleSettings
        for field, info in model.model_fields.items():
            key = f"{module.name}_{field}".upper()
            if info.validation_alias is not None:
                raise ValueError(f"setting aliases are not supported: {key}")
            if key in owners:
                raise ValueError(f"duplicate setting: {key} ({owners[key]}, {module.name}.{field})")
            owners[key] = f"{module.name}.{field}"
    return set(owners)


def assemble(
    mcp: FastMCP, business: BusinessApp, environment: str, resources: AppResources
) -> tuple[str, ...]:
    configuration_keys(business)
    configs = {
        module.name: read_settings(
            module.settings_type or ModuleSettings, environment, f"{module.name.upper()}_"
        )
        for module in business.modules
    }
    if business.register_shared_resources:
        business.register_shared_resources(ResourceRegistry("shared", resources))
    contexts = {}
    for module in business.modules:
        name = module.name
        if module.register_resources:
            module.register_resources(ResourceRegistry(name, resources), configs[name])
        access = ResourceAccess(name, module.shared_resources, resources)
        contexts[name] = ModuleContext(name, configs[name], access)
    owners: dict[str, str] = {}
    for module in business.modules:
        module.register_tools(ToolRegistry(mcp, module.name, owners), contexts[module.name])
    if not owners and environment != "local":
        raise ValueError(f"no tools registered in {environment}")
    return tuple(configs)
