from ..config import Settings
from .azure_openai import AzureEmbedder
from .base import EMBEDDING_DIMENSIONS, Embedder
from .fixture import FixtureEmbedder


def build_embedder(settings: Settings) -> Embedder:
    if settings.embedding_provider == "azure_openai":
        return AzureEmbedder(
            endpoint=settings.azure_endpoint,
            deployment=settings.azure_embedding_deployment,
            api_version=settings.azure_api_version,
            api_key=settings.azure_api_key,
        )
    return FixtureEmbedder()


__all__ = ["EMBEDDING_DIMENSIONS", "Embedder", "FixtureEmbedder", "build_embedder"]
