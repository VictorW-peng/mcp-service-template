"""Input and output models for the demo tools."""

from pydantic import BaseModel, Field


class EchoInput(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    uppercase: bool = False


class EchoResult(BaseModel):
    text: str


class SumInput(BaseModel):
    numbers: list[float] = Field(min_length=1)


class SumResult(BaseModel):
    total: float
    count: int
