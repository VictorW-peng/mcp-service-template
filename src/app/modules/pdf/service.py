"""Compose PDF capabilities with the application's shared clients."""

from dataclasses import dataclass
from pathlib import Path

from app.clients import ApplicationClients
from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.pdf_content_service import PdfContentService
from app.modules.pdf.pdf_generation_service import PdfGenerationService
from app.modules.pdf.pdf_renderer import SafePdfRenderer
from app.modules.pdf.pdf_text_service import PdfTextService


@dataclass(frozen=True)
class PdfServices:
    text: PdfTextService
    content: PdfContentService
    generation: PdfGenerationService


def build_services(clients: ApplicationClients, settings: PdfProcessorSettings) -> PdfServices:
    return PdfServices(
        text=PdfTextService(clients.dify_files, settings),
        content=PdfContentService(clients.dify_files, settings),
        generation=PdfGenerationService(
            minio=clients.minio,
            renderer=SafePdfRenderer(Path(__file__).parent / "templates"),
            settings=settings,
        ),
    )
