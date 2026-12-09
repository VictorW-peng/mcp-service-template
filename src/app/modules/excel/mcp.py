"""Register Excel tools on the application's single MCP server."""

from mcp.server.fastmcp import FastMCP

from app.modules.excel.config import ExcelProcessorSettings
from app.modules.excel.service import ExcelService
from app.modules.excel.tools.content_to_excel import register_content_to_excel_tool
from app.modules.excel.tools.excel_to_content import register_excel_to_content_tool
from app.modules.excel.tools.fill_excel_template import register_fill_excel_template_tool
from app.modules.excel.tools.read_excel import register_read_excel_tool
from app.modules.excel.tools.write_excel_cells import register_write_excel_cells_tool
from app.modules.excel.tools.write_excel_rows import register_write_excel_rows_tool


def register_tools(mcp: FastMCP, service: ExcelService, settings: ExcelProcessorSettings) -> None:
    register_excel_to_content_tool(mcp, service)
    register_content_to_excel_tool(mcp, service)
    register_fill_excel_template_tool(mcp, service)
    if settings.enable_legacy_tools:
        register_read_excel_tool(mcp, service)
        register_write_excel_rows_tool(mcp, service)
        register_write_excel_cells_tool(mcp, service)
