"""The public result contract. Business modules import these via app.extensions."""

from app.core.results.errors import BusinessError
from app.core.results.models import (
    ListResult,
    PageInfo,
    ResultMeta,
    ResultSource,
    TruncationReason,
    build_result_meta,
)
from app.core.results.output import OutputContext, OutputPolicy
from app.core.results.policy import ResultPolicy, ToolResultPolicy

__all__ = [
    "BusinessError",
    "ListResult",
    "OutputContext",
    "OutputPolicy",
    "PageInfo",
    "ResultMeta",
    "ResultPolicy",
    "ResultSource",
    "ToolResultPolicy",
    "TruncationReason",
    "build_result_meta",
]
