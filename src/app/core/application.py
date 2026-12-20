"""One ASGI application, one MCP transport, and one shared resource lifecycle."""

from contextlib import asynccontextmanager
from dataclasses import replace

from fastapi import FastAPI
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from app.core.access.models import DelegationVerifier
from app.core.config import Settings, build_execution_policy, build_result_policy, load_settings
from app.core.execution.runner import ExecutionSupervisor
from app.core.modules import BusinessApp, assemble
from app.core.nacos.client import build_nacos_client
from app.core.nacos.registry import NacosRegistry
from app.core.resources import AppResources
from app.core.security import RequestSecurityMiddleware
from app.core.tool_contract import ToolSpec
from app.core.tools import ServiceMCP
from app.observability.audit import AuditRecorder, AuditSink, JsonLogAuditSink
from app.observability.http import install_metrics_endpoint
from app.observability.logging import configure_logging
from app.observability.metrics import AppMetrics


async def _registered_tools(mcp) -> tuple[ToolSpec, ...]:
    """Read the tool contract from the MCP server itself, so it cannot drift from a second list."""
    return tuple(
        ToolSpec(
            name=tool.name,
            description=tool.description or "",
            input_schema=tool.inputSchema or {},
        )
        for tool in await mcp.list_tools()
    )


def create_app(
    settings: Settings | None = None,
    *,
    resources: AppResources | None = None,
    business: BusinessApp | None = None,
    nacos_client_factory=None,
    audit_sink: AuditSink | None = None,
    delegation_verifier: DelegationVerifier | None = None,
) -> FastAPI:
    if business is None:
        from app.modules import application

        business = application
    resolved = settings or load_settings()
    configure_logging(resolved.observability_log_level, resolved.observability_log_format)
    shared = resources or AppResources()
    supervisor = ExecutionSupervisor(resolved.mcp_shutdown_timeout_seconds)
    execution = replace(build_execution_policy(resolved), _supervisor=supervisor)
    result_policy = build_result_policy(resolved)
    mcp = ServiceMCP(
        name=resolved.app_service_name,
        instructions=f"{resolved.app_service_name} MCP tools",
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=resolved.mcp_allowed_hosts,
            allowed_origins=resolved.mcp_allowed_origins,
        ),
    )
    module_names = assemble(
        mcp, business, resolved.app_env, shared, execution=execution, results=result_policy
    )
    mcp.configure_access(resolved, delegation_verifier)
    registry = NacosRegistry(
        settings=resolved,
        service_name=resolved.app_service_name,
        service_version=resolved.app_service_version,
        description=f"{resolved.app_service_name} MCP tools",
        tool_provider=lambda: _registered_tools(mcp),
        client_factory=nacos_client_factory or build_nacos_client,
    )
    shared.register(
        "nacos",
        enabled=resolved.nacos_enabled,
        start=registry.start,
        close=registry.close,
        value=registry,
    )

    metrics = AppMetrics(
        resolved.observability_metrics_namespace, resolved.observability_metrics_enabled
    )
    audit = AuditRecorder(
        audit_sink if audit_sink is not None else JsonLogAuditSink(),
        metrics,
        resolved.observability_audit_queue_size,
        resolved.observability_audit_drain_timeout_seconds,
    )
    observer = mcp.configure_observation(resolved, audit, metrics)
    transport = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        try:
            await shared.start()
            if (
                resolved.nacos_enabled
                and resolved.nacos_required
                and shared.statuses().get("nacos") != "ready"
            ):
                raise RuntimeError(shared.error_message("nacos") or "Nacos registration failed")
            audit.start()
            async with mcp.session_manager.run():
                app.state.ready = True
                try:
                    yield
                finally:
                    app.state.ready = False
                    await supervisor.shutdown()
        finally:
            try:
                await audit.close()
            finally:
                await shared.close()

    app = FastAPI(title=resolved.app_service_name, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.ready = False
    app.state.mcp = mcp
    app.state.resources = shared
    app.state.modules = module_names
    app.state.registry = registry
    app.state.execution_policy = execution
    app.state.execution_supervisor = supervisor
    app.state.result_policy = result_policy

    @app.get("/health")
    @app.get("/health/liveness")
    def liveness():
        return {"status": "ok", "service": resolved.app_service_name}

    @app.get("/health/readiness")
    def readiness():
        statuses = shared.statuses()
        ready = app.state.ready and shared.ready()
        return JSONResponse(
            {
                "status": "ready" if ready else "not-ready",
                "modules": module_names,
                "capabilities": statuses,
            },
            status_code=200 if ready else 503,
        )

    app.state.audit = audit
    app.state.metrics = metrics
    install_metrics_endpoint(app, metrics, resolved.observability_metrics_token)
    app.add_middleware(
        RequestSecurityMiddleware, token=resolved.bearer_token_value, observer=observer
    )
    # Mount after health/metrics so the SDK serves the exact /mcp endpoint without a redirect.
    app.mount("/", transport)
    return app
