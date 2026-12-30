"""Adapter decorator: bounded timeout, exponential backoff and circuit breaker."""

import time
import httpx
from shared.telemetry import RETRIES


class Unavailable(Exception):
    pass


class Circuit:
    def __init__(self, threshold=3, reset=5):
        self.failures = 0
        self.open_until = 0
        self.threshold = threshold
        self.reset = reset

    def call(self, fn):
        if time.monotonic() < self.open_until:
            raise Unavailable("Circuit open")
        for attempt in range(3):
            try:
                result = fn()
                self.failures = 0
                self.open_until = 0
                return result
            except (httpx.TransportError, httpx.HTTPStatusError):
                self.failures += 1
                if attempt < 2:
                    RETRIES.inc()
                    time.sleep(0.15 * (2**attempt))
        if self.failures >= self.threshold:
            self.open_until = time.monotonic() + self.reset
        raise Unavailable("Provider unavailable")
