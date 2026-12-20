"""Register the single ownership-scoped receipt query after ordinary tools."""

from typing import TYPE_CHECKING, Annotated

from pydantic import Field

from app.core.execution.errors import ExecutionState
from app.core.results.errors import internal_failure
from app.core.results.models import ResultSource, build_result_meta

from .context import access_call, current_access_context
from .models import OPERATION_ID, OperationReceipt, OperationReceiptResult, ReceiptProvider
from .policy import ToolAccessPolicy

if TYPE_CHECKING:
    from app.core.tools import ToolRegistry


def register_receipt(tools: "ToolRegistry", provider: ReceiptProvider):
    from app.core.tools import ToolMetadata

    if not isinstance(getattr(provider, "source", None), ResultSource) or not callable(
        getattr(provider, "lookup", None)
    ):
        raise ValueError("invalid receipt_provider")
    source = provider.source

    @tools.tool(
        metadata=ToolMetadata(read_only=True),
        access=ToolAccessPolicy(authorize=provider),
        structured_output=True,
    )
    async def get_operation_receipt(
        operation_id: Annotated[str, Field(pattern=OPERATION_ID, description="待核验的操作标识。")],
    ) -> OperationReceiptResult:
        """查询当前主体的操作回执。未找到不能推断未执行，请人工核实，禁止自动重试。"""
        call = access_call.get()
        call.operation = operation_id
        receipt = await provider.lookup(operation_id, principal=current_access_context().principal)
        if receipt is not None and (
            type(receipt) is not OperationReceipt or receipt.operation_id != operation_id
        ):
            raise internal_failure(ExecutionState.COMPLETED)
        call.receipt_found = receipt is not None
        call.receipt_state = receipt.execution_state if receipt else None
        return OperationReceiptResult(
            found=receipt is not None,
            receipt=receipt,
            result_meta=build_result_meta(sources=[source], data_time=None),
        )
