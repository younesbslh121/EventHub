import json, os, time
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from prometheus_client import Counter, Histogram, Gauge

REQUESTS = Counter(
    "eventhub_http_requests_total", "HTTP requests", ["service", "method", "status"]
)
LATENCY = Histogram(
    "eventhub_http_duration_seconds",
    "HTTP latency",
    ["service"],
    buckets=(0.01, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10),
)
FLOWS = Counter("eventhub_flow_total", "Completed business flows", ["flow", "outcome"])
FLOW_TIME = Histogram(
    "eventhub_flow_duration_seconds",
    "End-to-end flow latency",
    ["flow"],
    buckets=(0.1, 0.5, 1, 2, 3, 5, 10, 20, 60, 300, 600),
)
RETRIES = Counter("eventhub_provider_retries_total", "External provider retries")
PENDING = Gauge("eventhub_outbox_pending", "Pending outbox messages")


def setup(service):
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces")
            )
        )
    trace.set_tracer_provider(provider)
    return trace.get_tracer(service)


def log(event, **fields):
    ctx = trace.get_current_span().get_span_context()
    print(
        json.dumps(
            {
                "time": time.time(),
                "event": event,
                "trace_id": format(ctx.trace_id, "032x"),
                **fields,
            }
        ),
        flush=True,
    )
