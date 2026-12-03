"""Azure OpenAI embeddings through LangChain. Not verified live in this workspace.

Retries are disabled in the SDK; the shared policy in memory/write.py decides every retry.
Provider exception text is dropped, because it can echo episode content or endpoints.
"""

import openai
from langchain_openai import AzureOpenAIEmbeddings

from ..errors import ProviderRejected, ProviderTimeout, ProviderUnavailable
from .base import EMBEDDING_DIMENSIONS, Embedder


class AzureEmbedder(Embedder):
    name = "azure_openai"
    deterministic = False

    def __init__(self, endpoint: str, deployment: str, api_version: str, api_key: str):
        self.model = deployment or ""
        self._client = (
            AzureOpenAIEmbeddings(
                azure_endpoint=endpoint,
                azure_deployment=deployment,
                api_version=api_version,
                api_key=api_key,
                max_retries=0,
                dimensions=EMBEDDING_DIMENSIONS,
            )
            if endpoint and deployment
            else None
        )

    @property
    def configured(self) -> bool:
        return self._client is not None

    async def embed(self, text: str, *, attempt: int = 1, scenario: str = "none") -> list[float]:
        if self._client is None:
            raise ProviderRejected()
        try:
            return await self._client.aembed_query(text)
        except TimeoutError as exc:
            raise ProviderTimeout() from exc
        except openai.APITimeoutError as exc:
            raise ProviderTimeout() from exc
        except (
            openai.APIConnectionError,
            openai.InternalServerError,
            openai.RateLimitError,
        ) as exc:
            raise ProviderUnavailable() from exc
        except openai.OpenAIError as exc:
            raise ProviderRejected() from exc
