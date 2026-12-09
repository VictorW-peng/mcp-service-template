"""Demo business logic; replace this file with your own domain."""

from app.modules.demo.errors import DemoLimitError
from app.modules.demo.schemas import EchoInput, EchoResult, SumInput, SumResult


class DemoService:
    def __init__(self, max_items: int) -> None:
        self._max_items = max_items

    def echo(self, request: EchoInput) -> EchoResult:
        text = request.text.upper() if request.uppercase else request.text
        return EchoResult(text=text)

    def summarize(self, request: SumInput) -> SumResult:
        if len(request.numbers) > self._max_items:
            raise DemoLimitError(self._max_items)
        return SumResult(total=sum(request.numbers), count=len(request.numbers))
