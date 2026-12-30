import os
import httpx
from opentelemetry import trace
from opentelemetry.propagate import inject
from shared.security import INTERNAL


def call(service, path, method="GET", data=None, token=None, timeout=6):
    headers = {"x-internal-token": INTERNAL}
    inject(headers)
    if token:
        headers["Authorization"] = token
    base = os.getenv(
        service.upper().replace("-", "_") + "_URL", "http://" + service + ":8000"
    )
    with trace.get_tracer("http-adapter").start_as_current_span(
        method + " " + service + path
    ):
        inject(headers)
        r = httpx.request(
            method, base + path, json=data, headers=headers, timeout=timeout
        )
    return r
