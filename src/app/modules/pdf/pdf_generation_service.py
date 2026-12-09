"""Generate bounded PDF files and deliver them through MinIO."""

from __future__ import annotations

import asyncio
from hashlib import sha256
import json
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from app.modules.pdf.config import PdfProcessorSettings
from app.modules.pdf.schemas.pdf_generation import ContentToPdfInput, ContentToPdfResult
from app.modules.pdf.errors import DocumentProcessorError, ErrorCode


class PdfGenerationService:
    def __init__(
        self,
        *,
        minio: Any,
        renderer: Any,
        settings: PdfProcessorSettings,
    ) -> None:
        self.minio = minio
        self.renderer = renderer
        self.settings = settings

    async def generate(self, request: ContentToPdfInput) -> ContentToPdfResult:
        self._validate_options(request)
        try:
            data = await asyncio.to_thread(self.renderer.render, request)
        except DocumentProcessorError:
            raise
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.PDF_GENERATION_FAILED,
                "PDF 生成失败。",
            ) from None
        if len(data) > self.settings.maximum_generated_pdf_bytes:
            raise DocumentProcessorError(
                ErrorCode.PDF_GENERATION_FAILED,
                "生成的 PDF 超过服务允许大小。",
            )

        object_name = self._output_name(request.filename, request.output_prefix)
        try:
            await self.minio.upload_bytes(
                object_name,
                data,
                content_type="application/pdf",
            )
        except Exception:
            raise DocumentProcessorError(
                ErrorCode.OUTPUT_UPLOAD_FAILED,
                "生成的 PDF 上传失败。",
            ) from None
        try:
            download_url = await self.minio.presigned_get_url(
                object_name,
                expiry_seconds=request.download_url_expiry_seconds,
            )
        except Exception:
            await self._remove_best_effort(object_name)
            raise DocumentProcessorError(
                ErrorCode.OUTPUT_UPLOAD_FAILED,
                "无法生成 PDF 下载地址。",
            ) from None

        return ContentToPdfResult(
            output_object_name=object_name,
            download_url=download_url,
            filename=request.filename,
            size_bytes=len(data),
            sha256=sha256(data).hexdigest(),
        )

    def _validate_options(self, request: ContentToPdfInput) -> None:
        if not (
            self.settings.presign_min_seconds
            <= request.download_url_expiry_seconds
            <= self.settings.presign_max_seconds
        ):
            raise DocumentProcessorError(
                ErrorCode.INVALID_REQUEST,
                "下载地址有效期超出服务允许范围。",
            )
        serialized_size = len(request.content or "")
        if request.template_data is not None:
            serialized_size += len(
                json.dumps(request.template_data, ensure_ascii=False, default=str)
            )
        if serialized_size > self.settings.maximum_generated_content_chars:
            raise DocumentProcessorError(
                ErrorCode.INVALID_REQUEST,
                "PDF 生成内容超过服务允许范围。",
            )
        if request.output_prefix is not None:
            allowed = self.settings.output_prefix.rstrip("/")
            requested = request.output_prefix.rstrip("/")
            if requested != allowed and not requested.startswith(allowed + "/"):
                raise DocumentProcessorError(
                    ErrorCode.INVALID_REQUEST,
                    "输出对象前缀不在服务允许范围内。",
                )

    def _output_name(self, filename: str, prefix: str | None) -> str:
        root = (prefix or self.settings.output_prefix).strip("/")
        stem = PurePosixPath(filename).stem
        return f"{root}/{uuid4().hex}/{stem}.pdf"

    async def _remove_best_effort(self, object_name: str) -> None:
        try:
            await self.minio.remove_object(object_name)
        except Exception:
            return
