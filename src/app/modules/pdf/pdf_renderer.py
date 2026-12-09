"""Safe rendering of Markdown, restricted HTML, and approved templates to PDF."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import bleach
from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateNotFound, select_autoescape
import markdown
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from xhtml2pdf import pisa

from app.modules.pdf.schemas.pdf_generation import ContentToPdfInput
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode


ALLOWED_TAGS = {
    "a",
    "b",
    "blockquote",
    "br",
    "code",
    "em",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "i",
    "li",
    "ol",
    "p",
    "pre",
    "strong",
    "table",
    "tbody",
    "td",
    "th",
    "thead",
    "tr",
    "ul",
}
ALLOWED_ATTRIBUTES = {
    "a": ["href", "title"],
    "td": ["colspan", "rowspan"],
    "th": ["colspan", "rowspan"],
}
BASE_STYLES = """
@page { size: A4; margin: 18mm 16mm 18mm 16mm; }
body { font-family: STSong-Light; font-size: 11pt; line-height: 1.55; color: #222; }
h1 { font-size: 22pt; margin: 0 0 14pt 0; }
h2 { font-size: 17pt; margin: 14pt 0 8pt 0; }
h3 { font-size: 14pt; margin: 12pt 0 6pt 0; }
p { margin: 0 0 8pt 0; }
table { width: 100%; border-collapse: collapse; margin: 8pt 0 12pt 0; }
th, td { border: 0.6pt solid #888; padding: 5pt; vertical-align: top; }
th { background-color: #f0f2f5; }
pre, code { font-family: Courier; font-size: 9pt; }
blockquote { border-left: 2pt solid #aaa; padding-left: 8pt; color: #555; }
"""


class SafePdfRenderer:
    def __init__(self, template_directory: Path) -> None:
        self.template_directory = template_directory.resolve()
        self.environment = Environment(
            loader=FileSystemLoader(str(self.template_directory)),
            autoescape=select_autoescape(("html", "xml")),
            undefined=StrictUndefined,
        )
        try:
            pdfmetrics.getFont("STSong-Light")
        except KeyError:
            pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))

    def render(self, request: ContentToPdfInput) -> bytes:
        body = self._body(request)
        html = (
            "<!doctype html><html><head><meta charset=\"utf-8\">"
            f"<style>{BASE_STYLES}</style></head><body>{body}</body></html>"
        )
        output = BytesIO()
        try:
            status = pisa.CreatePDF(
                src=html,
                dest=output,
                encoding="utf-8",
                link_callback=self._deny_external_resource,
            )
        except DocumentProcessorError:
            raise
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.PDF_GENERATION_FAILED,
                "PDF 生成失败。",
            ) from None
        if status.err:
            raise DocumentProcessorError(
                ErrorCode.PDF_GENERATION_FAILED,
                "PDF 生成失败。",
            )
        data = output.getvalue()
        if not data.startswith(b"%PDF"):
            raise DocumentProcessorError(
                ErrorCode.PDF_GENERATION_FAILED,
                "PDF 生成失败。",
            )
        return data

    def _body(self, request: ContentToPdfInput) -> str:
        if request.content_format == "template":
            assert request.template_id is not None
            try:
                template = self.environment.get_template(f"{request.template_id}.html")
            except TemplateNotFound:
                raise DocumentProcessorError(
                    ErrorCode.TEMPLATE_NOT_FOUND,
                    "PDF 模板不存在。",
                ) from None
            data = request.template_data or {}
            return template.render(**data, data=data)

        assert request.content is not None
        raw_html = (
            markdown.markdown(
                request.content,
                extensions=["fenced_code", "sane_lists", "tables"],
            )
            if request.content_format == "markdown"
            else request.content
        )
        return bleach.clean(
            raw_html,
            tags=ALLOWED_TAGS,
            attributes=ALLOWED_ATTRIBUTES,
            protocols={"http", "https", "mailto"},
            strip=True,
            strip_comments=True,
        )

    @staticmethod
    def _deny_external_resource(uri: str, _: str | None = None) -> str:
        raise DocumentProcessorError(
            ErrorCode.PDF_GENERATION_FAILED,
            "PDF 内容引用了不允许的外部资源。",
        )
