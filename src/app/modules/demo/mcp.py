"""Register the demo tools on the application's single MCP server."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.extensions import ModuleContext, PublicToolError, ToolRegistry
from app.modules.demo.config import DemoSettings
from app.modules.demo.errors import DemoError, ErrorCode
from app.modules.demo.schemas import EchoInput, SumInput
from app.modules.demo.service import DemoService

Result = TypeVar("Result", bound=BaseModel)


def _call(tool: str, run: Callable[[], Result]) -> dict[str, Any]:
    """Run one tool call and translate failures into stable public codes."""
    try:
        result = run()
    except ValidationError:
        raise PublicToolError(
            f"{ErrorCode.INVALID_REQUEST.value}: Tool 输入参数不符合约定。"
        ) from None
    except DemoError as exc:
        raise PublicToolError(f"{exc.code.value}: {exc.public_message}") from None
    except Exception:
        raise PublicToolError(f"{ErrorCode.INTERNAL_ERROR.value}: {tool} 执行失败。") from None
    return result.model_dump(mode="json")


def register_tools(tools: ToolRegistry, context: ModuleContext[DemoSettings]) -> None:
    service = DemoService(context.settings.max_items)

    @tools.tool(name="echo", structured_output=True)
    def echo(text: str, uppercase: bool = False) -> dict[str, Any]:
        """Return the given text unchanged, or upper-cased when asked."""
        return _call("echo", lambda: service.echo(EchoInput(text=text, uppercase=uppercase)))

    @tools.tool(name="sum_numbers", structured_output=True)
    def sum_numbers(numbers: list[float]) -> dict[str, Any]:
        """Add a list of numbers, up to the configured item limit."""
        return _call("sum_numbers", lambda: service.summarize(SumInput(numbers=numbers)))
