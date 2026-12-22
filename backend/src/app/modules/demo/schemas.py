"""Input and output models for the demo tools."""

from pydantic import BaseModel, Field


class EchoInput(BaseModel):
    text: str = Field(
        min_length=1,
        max_length=2000,
        description="要回显的文本，按字符计，长度 1–2000。",
    )
    uppercase: bool = Field(
        default=False,
        description="为 true 时把文本转为大写；默认 false。",
    )


class EchoResult(BaseModel):
    text: str = Field(description="回显后的文本；uppercase=true 时为大写。")


class SumInput(BaseModel):
    numbers: list[float] = Field(
        min_length=1,
        description="要求和的数字列表，至少 1 项；元素个数上限由 DEMO_MAX_ITEMS 配置决定。",
    )


class SumResult(BaseModel):
    total: float = Field(description="所有数字的合计，单位与输入数字一致。")
    count: int = Field(description="参与求和的数字个数，单位个。")
