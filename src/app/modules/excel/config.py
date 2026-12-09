from pydantic import BaseModel, Field


class ExcelProcessorSettings(BaseModel):
    enabled: bool = True
    enable_legacy_tools: bool = True
    max_excel_bytes: int = Field(default=10_485_760, gt=0)
    max_read_rows: int = Field(default=500, ge=1)
    max_read_columns: int = Field(default=200, ge=1)
    max_write_rows: int = Field(default=100, ge=1)
    max_cell_writes: int = Field(default=500, ge=1)
    max_create_sheets: int = Field(default=20, ge=1, le=255)
    max_create_rows: int = Field(default=5000, ge=1)
    max_create_columns: int = Field(default=200, ge=1, le=16_384)
    max_template_operations: int = Field(default=100, ge=1)
    output_prefix: str = "outputs/excel-processor"
    presign_min_seconds: int = Field(default=60, ge=1)
    presign_max_seconds: int = Field(default=86_400, ge=1)

