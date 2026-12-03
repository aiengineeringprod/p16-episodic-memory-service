import os

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter, Histogram

tracer = trace.get_tracer("p16-episodic-memory-service", "1.0.0")

operations = Counter("p16_operations", "Terminal memory operation outcomes", ["action", "outcome"])
embedding_attempts = Counter("p16_embedding_attempts", "Embedder attempts by outcome", ["outcome"])
retries = Counter("p16_retries", "Embedder attempts scheduled for retry", ["category"])
expired_episodes = Counter("p16_expired_episodes", "Episodes whose content was purged")
recall_hits = Histogram(
    "p16_recall_hits", "Hits returned per recall", buckets=(0, 1, 2, 3, 5, 8, 10)
)
latency = Histogram(
    "p16_operation_duration_seconds",
    "End-to-end operation latency including embedding retries",
    ["action"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5),
)


def configure_tracing() -> TracerProvider:
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    provider = TracerProvider(
        resource=Resource.create({"service.name": "p16-episodic-memory-service"})
    )
    trace.set_tracer_provider(provider)
    if not endpoint:
        return provider
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    return provider
