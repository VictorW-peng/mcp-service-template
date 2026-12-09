"""Shared external clients, instantiated once for the entire MCP application."""

from dataclasses import dataclass

from app.clients.dify_file_client import DifyFileClient
from app.clients.minio_client import MinioClient
from app.core.config import Settings
from app.core.resources import AppResources


@dataclass(frozen=True)
class ApplicationClients:
    resources: AppResources
    dify_files: DifyFileClient
    minio: MinioClient


def build_clients(settings: Settings) -> ApplicationClients:
    resources = AppResources()
    dify = DifyFileClient(settings.dify_files)
    minio = MinioClient(settings.minio)
    for name, enabled, client in (
        ("dify_files", settings.dify_files.enabled, dify),
        ("minio", settings.minio.enabled, minio),
    ):
        resources.register(name, enabled=enabled, start=client.start, close=client.close, value=client)
    return ApplicationClients(resources, dify, minio)
