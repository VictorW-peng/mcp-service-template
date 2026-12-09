"""Deterministic conversion from PDF files to bounded LLM-ready content."""

from __future__ import annotations

import json
from typing import Any

import fitz

from app.clients.dify_file_client import DifyFileDownloadError, DifyFileTooLargeError
from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.schemas.pdf_content import (
    PdfContentPage,
    PdfMetadata,
    PdfTable,
    PdfToContentInput,
    PdfToContentResult,
)
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode


class PdfContentService:
    def __init__(self, dify_files: Any, settings: PdfProcessorSettings) -> None:
        self.dify_files = dify_files
        self.settings = settings

    async def convert(self, request: PdfToContentInput) -> PdfToContentResult:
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
            selected_pages = self._select_pages(request.pages, page_count)
            pages, tables, warnings = self._extract_pages(
                document,
                selected_pages,
                parse_mode=request.parse_mode,
                include_tables=request.include_tables,
            )
            metadata = self._metadata(document)
        except DocumentProcessorError:
            raise
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.PDF_PARSE_FAILED,
                "PDF 文件无法解析。",
            ) from None
        finally:
            document.close()

        if not any(page.content.strip() for page in pages):
            raise DocumentProcessorError(
                ErrorCode.PDF_TEXT_NOT_AVAILABLE,
                "PDF 没有可用内容；扫描件需要启用 OCR。",
            )

        content = self._format_content(
            request.output_format,
            pages,
            tables,
            metadata,
        )
        if len(content) > self.settings.maximum_pdf_text_chars:
            content = content[: self.settings.maximum_pdf_text_chars]
            warnings.append("PDF_CONTENT_TRUNCATED")

        methods = {page.parse_method for page in pages}
        parse_method = "mixed" if len(methods) > 1 else methods.pop()
        return PdfToContentResult(
            filename=request.filename,
            page_count=page_count,
            selected_pages=selected_pages,
            content=content,
            pages=pages,
            tables=tables,
            metadata=metadata,
            parse_method=parse_method,
            output_format=request.output_format,
            warnings=list(dict.fromkeys(warnings)),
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

    def _select_pages(self, expression: str | None, page_count: int) -> list[int]:
        if expression is None:
            result = list(range(1, page_count + 1))
        else:
            result = []
            for part in expression.replace(" ", "").split(","):
                if not part:
                    self._invalid_pages()
                if "-" in part:
                    if part.count("-") != 1:
                        self._invalid_pages()
                    start_text, end_text = part.split("-", 1)
                    if not start_text.isdigit() or not end_text.isdigit():
                        self._invalid_pages()
                    start, end = int(start_text), int(end_text)
                    if start < 1 or end < start or end > page_count:
                        self._invalid_pages()
                    candidates = range(start, end + 1)
                else:
                    if not part.isdigit():
                        self._invalid_pages()
                    page_number = int(part)
                    if page_number < 1 or page_number > page_count:
                        self._invalid_pages()
                    candidates = (page_number,)
                for page_number in candidates:
                    if page_number not in result:
                        result.append(page_number)
        if not result or len(result) > self.settings.maximum_selected_pages:
            self._invalid_pages()
        return result

    @staticmethod
    def _invalid_pages() -> None:
        raise DocumentProcessorError(
            ErrorCode.INVALID_REQUEST,
            "PDF 页码范围无效或超过服务允许范围。",
        )

    def _extract_pages(
        self,
        document: fitz.Document,
        selected_pages: list[int],
        *,
        parse_mode: str,
        include_tables: bool,
    ) -> tuple[list[PdfContentPage], list[PdfTable], list[str]]:
        warnings: list[str] = []
        pages: list[PdfContentPage] = []
        tables: list[PdfTable] = []
        remaining = self.settings.maximum_pdf_text_chars

        for page_number in selected_pages:
            page = document[page_number - 1]
            text = "" if parse_mode == "ocr" else page.get_text("text", sort=True).strip()
            parse_method = "text"
            should_ocr = parse_mode == "ocr" or (
                parse_mode == "auto"
                and len(text) < self.settings.minimum_page_text_chars_for_ocr
            )
            if should_ocr:
                ocr_text = self._ocr_page(page, page_number, parse_mode, warnings)
                if ocr_text:
                    text = ocr_text
                    parse_method = "ocr"

            if len(text) > self.settings.maximum_page_text_chars:
                text = text[: self.settings.maximum_page_text_chars]
                warnings.append("PAGE_TEXT_TRUNCATED")
            bounded = text[:remaining]
            if len(bounded) < len(text):
                warnings.append("PDF_TEXT_TRUNCATED")
            remaining = max(remaining - len(bounded), 0)

            page_table_indexes: list[int] = []
            if include_tables:
                extracted = self._extract_tables(page, page_number, warnings)
                for table in extracted:
                    tables.append(table)
                    page_table_indexes.append(table.table_index)
            pages.append(
                PdfContentPage(
                    page_number=page_number,
                    content=bounded,
                    parse_method=parse_method,
                    table_indexes=page_table_indexes,
                )
            )
        return pages, tables, warnings

    def _ocr_page(
        self,
        page: fitz.Page,
        page_number: int,
        parse_mode: str,
        warnings: list[str],
    ) -> str:
        if not self.settings.ocr_enabled:
            if parse_mode == "ocr":
                raise DocumentProcessorError(
                    ErrorCode.OCR_NOT_AVAILABLE,
                    "PDF OCR 能力未启用。",
                )
            warnings.append(f"OCR_NOT_AVAILABLE:PAGE_{page_number}")
            return ""
        try:
            text_page = page.get_textpage_ocr(
                language=self.settings.ocr_languages,
                dpi=self.settings.ocr_dpi,
                full=True,
                tessdata=self.settings.ocr_tessdata_prefix,
            )
            return page.get_text("text", textpage=text_page, sort=True).strip()
        except Exception:
            if parse_mode == "ocr":
                raise DocumentProcessorError(
                    ErrorCode.OCR_NOT_AVAILABLE,
                    "PDF OCR 处理失败。",
                ) from None
            warnings.append(f"OCR_FAILED:PAGE_{page_number}")
            return ""

    @staticmethod
    def _extract_tables(
        page: fitz.Page,
        page_number: int,
        warnings: list[str],
    ) -> list[PdfTable]:
        try:
            finder = page.find_tables()
            result: list[PdfTable] = []
            for index, table in enumerate(finder.tables, start=1):
                rows = [
                    ["" if value is None else str(value).strip() for value in row]
                    for row in table.extract()
                ]
                if not rows:
                    continue
                result.append(
                    PdfTable(
                        page_number=page_number,
                        table_index=index,
                        rows=rows,
                        markdown=PdfContentService._table_markdown(rows),
                    )
                )
            return result
        except Exception:
            warnings.append(f"TABLE_EXTRACTION_FAILED:PAGE_{page_number}")
            return []

    @staticmethod
    def _table_markdown(rows: list[list[str]]) -> str:
        width = max(len(row) for row in rows)
        normalized = [row + [""] * (width - len(row)) for row in rows]

        def escaped(row: list[str]) -> str:
            return "| " + " | ".join(value.replace("|", "\\|") for value in row) + " |"

        header = normalized[0]
        body = normalized[1:]
        lines = [escaped(header), escaped(["---"] * width)]
        lines.extend(escaped(row) for row in body)
        return "\n".join(lines)

    @staticmethod
    def _metadata(document: fitz.Document) -> PdfMetadata:
        metadata = document.metadata or {}
        return PdfMetadata(
            title=str(metadata.get("title") or ""),
            author=str(metadata.get("author") or ""),
            subject=str(metadata.get("subject") or ""),
            keywords=str(metadata.get("keywords") or ""),
            creator=str(metadata.get("creator") or ""),
            producer=str(metadata.get("producer") or ""),
        )

    @staticmethod
    def _format_content(
        output_format: str,
        pages: list[PdfContentPage],
        tables: list[PdfTable],
        metadata: PdfMetadata,
    ) -> str:
        if output_format == "text":
            return "\n\n".join(page.content for page in pages)
        if output_format == "json":
            return json.dumps(
                {
                    "metadata": metadata.model_dump(mode="json"),
                    "pages": [page.model_dump(mode="json") for page in pages],
                    "tables": [table.model_dump(mode="json") for table in tables],
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )

        tables_by_page: dict[int, list[PdfTable]] = {}
        for table in tables:
            tables_by_page.setdefault(table.page_number, []).append(table)
        sections: list[str] = []
        for page in pages:
            part = [f"## 第 {page.page_number} 页", "", page.content]
            for table in tables_by_page.get(page.page_number, []):
                part.extend(
                    ["", f"### 表格 {table.table_index}", "", table.markdown]
                )
            sections.append("\n".join(part).strip())
        return "\n\n".join(sections)
