from pydantic import BaseModel, Field, SecretStr


class DifyFilesConfig(BaseModel):
    enabled: bool = True
    base_url: str = "http://127.0.0.1:13101"
    request_base_url: str | None = None
    connect_timeout_seconds: float = Field(default=10, gt=0)
    read_timeout_seconds: float = Field(default=60, gt=0)



class MinioConfig(BaseModel):
    enabled: bool = False
    endpoint: str = "minio:9000"
    access_key: str | None = None
    secret_key: SecretStr | None = None
    secure: bool = False
    bucket: str = "app"
    create_bucket: bool = False
    max_download_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    presigned_expiry_seconds: int = Field(default=3600, ge=1, le=604800)

