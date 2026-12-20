"""Ordered business declarations, validated before any tool registration."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
import inspect
from typing import Any, Generic, TypeVar


from app.core.access.models import ReceiptProvider
from app.core.access.operations import register_receipt
from app.core.config import ModuleSettings, Settings, read_settings
from app.core.execution.policy import ExecutionPolicy
from app.core.resources import AppResources, ResourceAccess, ResourceRegistry
from app.core.results.policy import ResultPolicy
from app.core.tools import ServiceMCP, ToolRegistry

T = TypeVar("T", bound=ModuleSettings)


class DuplicateModuleError(ValueError):
    pass


@dataclass(frozen=True)
class ModuleContext(Generic[T]):
    module_name: str
    settings: T
    resources: ResourceAccess
    execution: ExecutionPolicy = field(default_factory=ExecutionPolicy)
    results: ResultPolicy = field(default_factory=ResultPolicy)


@dataclass(frozen=True)
class ModuleDefinition(Generic[T]):
    name: str
    register_tools: Callable[[ToolRegistry, ModuleContext[T]], None]
    settings_type: type[T] | None = None
    register_resources: Callable[[ResourceRegistry, T], None] | None = None
    shared_resources: tuple[str, ...] = ()
    result_max_bytes: Callable[[T], int | None] | None = None
    receipt_provider: Callable[[ModuleContext[T]], ReceiptProvider] | None = None


@dataclass(frozen=True)
class BusinessApp:
    modules: tuple[ModuleDefinition[Any], ...] = ()
    register_shared_resources: Callable[..., None] | None = None
    shared_settings_type: type[ModuleSettings] | None = None


def configuration_keys(business: BusinessApp) -> set[str]:
    names = set()
    owners = {field.upper(): field for field in Settings.model_fields}
    reserved = {key.split("_")[0].lower() for key in owners} | {"shared"}
    shared_model = business.shared_settings_type
    if shared_model is not None:
        if not (isinstance(shared_model, type) and issubclass(shared_model, ModuleSettings)):
            raise ValueError("shared_settings_type must be a ModuleSettings subclass")
        for field_name, info in shared_model.model_fields.items():
            key = f"SHARED_{field_name}".upper()
            if info.validation_alias is not None:
                raise ValueError(f"setting aliases are not supported: {key}")
            if key in owners:
                raise ValueError(f"duplicate setting: {key} ({owners[key]}, shared.{field_name})")
            owners[key] = f"shared.{field_name}"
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
        for field_name, info in model.model_fields.items():
            key = f"{module.name}_{field_name}".upper()
            if info.validation_alias is not None:
                raise ValueError(f"setting aliases are not supported: {key}")
            if key in owners:
                raise ValueError(f"duplicate setting: {key} ({owners[key]}, {module.name}.{field_name})")
            owners[key] = f"{module.name}.{field_name}"
    return set(owners)


def assemble(
    mcp: ServiceMCP,
    business: BusinessApp,
    environment: str,
    resources: AppResources,
    execution: ExecutionPolicy | None = None,
    results: ResultPolicy | None = None,
) -> tuple[str, ...]:
    configuration_keys(business)
    providers = [module for module in business.modules if module.receipt_provider is not None]
    if len(providers) > 1:
        raise ValueError("only one receipt_provider is supported")
    policy = execution if execution is not None else ExecutionPolicy()
    result_policy = results if results is not None else ResultPolicy()
    if not isinstance(result_policy, ResultPolicy):
        raise ValueError("results must be a ResultPolicy")
    configs = {
        module.name: read_settings(
            module.settings_type or ModuleSettings, environment, f"{module.name.upper()}_"
        )
        for module in business.modules
    }
    shared_settings = None
    if business.shared_settings_type is not None:
        shared_settings = read_settings(business.shared_settings_type, environment, "SHARED_")
    if business.register_shared_resources:
        shared_registry = ResourceRegistry(
            "shared", resources, execution=policy, environment=environment
        )
        if business.shared_settings_type is not None:
            business.register_shared_resources(shared_registry, shared_settings)
        else:
            business.register_shared_resources(shared_registry)
    contexts = {}
    for module in business.modules:
        name = module.name
        if module.result_max_bytes is not None and not callable(module.result_max_bytes):
            raise ValueError(f"{name}.result_max_bytes must be callable")
        module_results = result_policy
        if module.result_max_bytes is not None:
            if inspect.iscoroutinefunction(module.result_max_bytes):
                raise ValueError(f"{name}.result_max_bytes must be synchronous")
            try:
                override = module.result_max_bytes(configs[name])
            except TypeError:
                raise ValueError(
                    f"{name}.result_max_bytes must accept the module settings"
                ) from None
            if override is not None:
                module_results = result_policy.with_overrides(max_output_bytes=override)
        if module.register_resources:
            module.register_resources(
                ResourceRegistry(name, resources, execution=policy, environment=environment),
                configs[name],
            )
        access = ResourceAccess(name, module.shared_resources, resources)
        contexts[name] = ModuleContext(name, configs[name], access, policy, module_results)
    owners: dict[str, str] = {}
    for module in business.modules:
        module.register_tools(
            ToolRegistry(mcp, module.name, owners, results=contexts[module.name].results),
            contexts[module.name],
        )
    if providers:
        module = providers[0]
        if "get_operation_receipt" in owners:
            raise ValueError("duplicate tool: get_operation_receipt")
        context = contexts[module.name]
        factory = module.receipt_provider
        if not callable(factory):
            raise ValueError("receipt_provider must be callable")
        provider = factory(context)
        register_receipt(ToolRegistry(mcp, module.name, owners, results=context.results), provider)
    if not owners and environment != "local":
        raise ValueError(f"no tools registered in {environment}")
    return tuple(configs)
