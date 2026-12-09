"""Register PDF tools on the application's single MCP server."""

from mcp.server.fastmcp import FastMCP

from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.service import PdfServices
from app.modules.pdf.tools.content_to_pdf import register_content_to_pdf_tool
from app.modules.pdf.tools.extract_pdf_text import register_extract_pdf_text_tool
from app.modules.pdf.tools.pdf_to_content import register_pdf_to_content_tool


def register_tools(mcp: FastMCP, services: PdfServices, settings: PdfProcessorSettings) -> None:
    register_pdf_to_content_tool(mcp, services.content)
    register_content_to_pdf_tool(mcp, services.generation)
    if settings.enable_legacy_extract_tool:
        register_extract_pdf_text_tool(mcp, services.text)
