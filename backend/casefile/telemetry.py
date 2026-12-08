"""OpenTelemetry spans, Prometheus metrics and structured JSON logs."""
from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Histogram

_provider = TracerProvider(resource=Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "casefile-omega")}))
if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(_provider)
tracer = trace.get_tracer("casefile")

NODE_SECONDS = Histogram("casefile_node_seconds", "Node latency", ["node"])
CLAIM_SECONDS = Histogram("casefile_claim_seconds", "End to end latency")
CLAIM_COST = Histogram("casefile_claim_cost_usd", "Metered cost per claim", buckets=(.001, .005, .01, .025, .05, .1, .25, 1))
CLAIMS = Counter("casefile_claims_total", "Claims by terminal state", ["terminal"])
REWORKS = Counter("casefile_rework_total", "Reviewer rework directives")

log = logging.getLogger("casefile")
if not log.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(handler)
    log.setLevel(os.getenv("LOG_LEVEL", "WARNING"))
    log.propagate = False


def event(name: str, **fields) -> None:
    log.info(json.dumps({"ts": time.time(), "event": name, **fields}, default=str))


@contextmanager
def span(name: str, spans: list | None = None, **attrs):
    start = time.perf_counter()
    with tracer.start_as_current_span(name) as s:
        for k, v in attrs.items():
            s.set_attribute(k, v)
        try:
            yield s
        finally:
            ms = round((time.perf_counter() - start) * 1000, 2)
            if spans is not None:
                spans.append({"name": name, "ms": ms, "trace_id": format(s.get_span_context().trace_id, "032x"),
                              "span_id": format(s.get_span_context().span_id, "016x")})
            event("span", span=name, ms=ms, **attrs)
