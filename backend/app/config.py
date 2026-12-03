import json
import os
from dataclasses import dataclass, field

from .contracts import POLICY_VERSION, Principal


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Secrets come from the environment, never from source."""

    database_url: str
    auth_keys: dict[str, Principal] = field(default_factory=dict)
    embedding_provider: str = "fixture"  # fixture | azure_openai
    azure_endpoint: str = ""
    azure_embedding_deployment: str = ""
    azure_api_version: str = "2024-10-21"
    azure_api_key: str = ""
    default_deadline_ms: int = 2000
    max_retries: int = 2
    backoff_base_seconds: float = 0.05
    backoff_cap_seconds: float = 0.5
    lease_seconds: int = 30
    max_concurrent_operations: int = 16
    max_content_chars: int = 4000
    policy_version: str = POLICY_VERSION

    @classmethod
    def from_env(cls) -> "Settings":
        keys = json.loads(os.environ["AUTH_KEYS"])
        if not isinstance(keys, dict) or not keys:
            raise ValueError("AUTH_KEYS must be a non-empty object")
        if any(len(key) < 32 or key.startswith("replace-") for key in keys):
            raise ValueError("Every API key must be random and at least 32 characters")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            auth_keys={key: Principal.model_validate(value) for key, value in keys.items()},
            embedding_provider=os.getenv("EMBEDDING_PROVIDER", "fixture"),
            azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", ""),
            azure_embedding_deployment=os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", ""),
            azure_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
            azure_api_key=os.getenv("AZURE_OPENAI_API_KEY", ""),
            default_deadline_ms=int(os.getenv("DEFAULT_DEADLINE_MS", "2000")),
            max_retries=int(os.getenv("MAX_RETRIES", "2")),
            lease_seconds=int(os.getenv("OPERATION_LEASE_SECONDS", "30")),
        )
