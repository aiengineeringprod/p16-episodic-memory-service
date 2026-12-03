"""Domain errors and the embedder failure taxonomy.

Messages are fixed strings. Provider exception text is never copied, because it can echo
episode content, endpoints or credentials.
"""


class DomainError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(code)


class ProviderTimeout(Exception):
    """The embedder did not answer in time. Embedding is a pure call, so it is retry-safe."""


class ProviderUnavailable(Exception):
    """The embedder refused or failed transiently. Retry-safe with bounded backoff."""


class ProviderRejected(Exception):
    """The embedder rejected the request or credentials. Never retried."""
