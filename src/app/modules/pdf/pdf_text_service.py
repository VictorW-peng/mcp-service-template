"""Deterministic text-layer extraction for one PDF file."""

from __future__ import annotations

from typing import Any

import fitz

from app.clients.dify_file_client import DifyFileDownloadError, DifyFileTooLargeError
from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.schemas.pdf_text import ExtractPdfTextInput, ExtractPdfTextResult, PdfPageText
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode


class PdfTextService:
    def __init__(self, dify_files: Any, settings: PdfProcessorSettings) -> None:
        self.dify_files = dify_files
        self.settings = settings

    async def extract(self, request: ExtractPdfTextInput) -> ExtractPdfTextResult:
        data = await self._download(request.file_url)
        try:
            document = fitz.open(stream=data, filetype="pdf")
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.PDF_PARSE_FAILED,
                "PDF 文件无法解析。",
            ) from None

        try:
            page_count = document.page_count
            if page_count < 1 or page_count > self.settings.maximum_pdf_pages:
                raise DocumentProcessorError(
                    ErrorCode.INVALID_REQUEST,
                    "PDF 页数超出服务允许范围。",
                )
            pages, warnings = self._extract_pages(document)
        except DocumentProcessorError:
            raise
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.PDF_PARSE_FAILED,
                "PDF 文件无法解析。",
            ) from None
        finally:
            document.close()

        combined = "\n\n".join(page.text for page in pages)[
            : self.settings.maximum_pdf_text_chars
        ]
        if len(combined.strip()) < self.settings.minimum_pdf_text_chars:
            raise DocumentProcessorError(
                ErrorCode.PDF_TEXT_NOT_AVAILABLE,
                "PDF 没有可用的文本层。",
            )
        return ExtractPdfTextResult(
            page_count=page_count,
            extracted_text=combined,
            pages=pages,
            warnings=warnings,
        )

    async def _download(self, url: str) -> bytes:
        try:
            return await self.dify_files.download_bytes(
                url,
                max_bytes=self.settings.max_pdf_bytes,
            )
        except DifyFileTooLargeError:
            raise DocumentProcessorError(
                ErrorCode.INPUT_FILE_TOO_LARGE,
                "PDF 文件超过允许的大小限制。",
            ) from None
        except DifyFileDownloadError:
            raise DocumentProcessorError(
                ErrorCode.INPUT_FILE_NOT_FOUND,
                "PDF 文件下载失败。",
            ) from None

    def _extract_pages(self, document: fitz.Document) -> tuple[list[PdfPageText], list[str]]:
        warnings: list[str] = []
        page_texts: list[str] = []
        for page in document:
            text = page.get_text("text").strip()
            if len(text) > self.settings.maximum_page_text_chars:
                text = text[: self.settings.maximum_page_text_chars]
                if "PAGE_TEXT_TRUNCATED" not in warnings:
                    warnings.append("PAGE_TEXT_TRUNCATED")
            page_texts.append(text)

        remaining = self.settings.maximum_pdf_text_chars
        bounded_pages: list[PdfPageText] = []
        for index, text in enumerate(page_texts, start=1):
            separator_size = 2 if bounded_pages else 0
            available = max(remaining - separator_size, 0)
            bounded = text[:available]
            if len(bounded) < len(text) and "PDF_TEXT_TRUNCATED" not in warnings:
                warnings.append("PDF_TEXT_TRUNCATED")
            bounded_pages.append(PdfPageText(page_number=index, text=bounded))
            remaining = max(remaining - separator_size - len(bounded), 0)

        return bounded_pages, warnings
