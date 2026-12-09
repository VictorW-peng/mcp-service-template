"""One ASGI application, one MCP transport, and one shared client lifecycle."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from app.clients import ApplicationClients, build_clients
from app.core.config import Settings, load_settings
from app.core.security import RequestSecurityMiddleware
from app.modules.excel.mcp import register_tools as register_excel_tools
from app.modules.excel.service import ExcelService
from app.modules.excel.integrity_checker import WorkbookIntegrityChecker
from app.modules.excel.workbook_content import WorkbookContentFormatter
from app.modules.excel.workbook_creator import WorkbookCreator
from app.modules.excel.workbook_reader import WorkbookReader
from app.modules.excel.workbook_writer import WorkbookWriter
from app.modules.pdf.mcp import register_tools as register_pdf_tools
from app.modules.pdf.service import build_services as build_pdf_services
from app.observability.http import install_metrics_endpoint
from app.observability.logging import configure_logging
from app.observability.metrics import AppMetrics


def create_app(settings: Settings | None = None, *, clients: ApplicationClients | None = None) -> FastAPI:
    resolved = settings or load_settings()
    configure_logging(resolved.observability)
    shared = clients or build_clients(resolved)
    mcp = FastMCP(
        name=resolved.app.service_name,
        instructions="Deterministic Excel and PDF processing with bounded file access.",
        streamable_http_path="/mcp", json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=resolved.mcp.allowed_hosts,
            allowed_origins=resolved.mcp.allowed_origins,
        ),
    )
    modules = []
    if resolved.excel.enabled:
        limits = resolved.excel
        excel = ExcelService(
            dify_files=shared.dify_files, minio=shared.minio,
            reader=WorkbookReader(max_rows=limits.max_read_rows, max_columns=limits.max_read_columns),
            content_formatter=WorkbookContentFormatter(), creator=WorkbookCreator(),
            writer=WorkbookWriter(), integrity_checker=WorkbookIntegrityChecker(), settings=limits,
        )
        register_excel_tools(mcp, excel, limits)
        modules.append("excel")
    if resolved.pdf.enabled:
        register_pdf_tools(mcp, build_pdf_services(shared, resolved.pdf), resolved.pdf)
        modules.append("pdf")
    transport = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        try:
            await shared.resources.start()
            async with mcp.session_manager.run():
                app.state.ready = True
                yield
        finally:
            app.state.ready = False
            await shared.resources.close()

    app = FastAPI(title=resolved.app.service_name, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.ready = False
    app.state.mcp = mcp
    app.state.clients = shared
    app.state.modules = tuple(modules)

    @app.get("/health")
    @app.get("/health/liveness")
    def liveness():
        return {"status": "ok", "service": resolved.app.service_name}

    @app.get("/health/readiness")
    def readiness():
        statuses = shared.resources.statuses()
        ready = app.state.ready and all(value in {"ready", "disabled"} for value in statuses.values())
        return JSONResponse(
            {"status": "ready" if ready else "not-ready", "modules": modules, "capabilities": statuses},
            status_code=200 if ready else 503,
        )

    install_metrics_endpoint(app, AppMetrics(resolved.observability.metrics_namespace))
    token = resolved.security.bearer_token
    app.add_middleware(RequestSecurityMiddleware, token=token.get_secret_value() if token else None)
    # Mount after health/metrics so the SDK serves the exact /mcp endpoint without a redirect.
    app.mount("/", transport)
    return app
