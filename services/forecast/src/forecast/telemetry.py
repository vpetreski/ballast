"""One JSON object per line on standard output; traces and metrics over OTLP/HTTP when a collector is named."""

import json
import os
import sys
import traceback
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from opentelemetry import metrics, propagate, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from forecast.clock import wall_us


def log(level: str, msg: str, **fields: object) -> None:
    ts = datetime.fromtimestamp(wall_us() / 1e6, UTC).isoformat(timespec="milliseconds")
    print(
        json.dumps({"ts": ts, "level": level, "service": "forecast", "msg": msg, **fields}), file=sys.stdout, flush=True
    )


def reason(error: BaseException) -> str:
    return traceback.format_exception_only(error)[-1].strip()


def start() -> Callable[[], None]:
    """Returns what to call at the end, so that the last seconds are not lost."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return lambda: None
    resource = Resource.create({"service.name": "forecast"})
    tracer = TracerProvider(resource=resource)
    tracer.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(timeout=2)))
    meter = MeterProvider([PeriodicExportingMetricReader(OTLPMetricExporter(timeout=2))], resource)
    trace.set_tracer_provider(tracer)
    metrics.set_meter_provider(meter)

    def stop() -> None:
        tracer.shutdown()
        meter.shutdown(timeout_millis=2000)

    return stop


def gauge(name: str, unit: str, read: Callable[[], float | None]) -> None:
    def observe(_: CallbackOptions) -> Iterable[Observation]:
        value = read()
        return [] if value is None else [Observation(value)]

    metrics.get_meter("forecast").create_observable_gauge(name, [observe], unit)


@contextmanager
def publishing(cause: str | None, **about: str | int) -> Iterator[list[tuple[str, str | bytes | None]]]:
    """A span for one publication, linked to the message that led to it. Yields the Kafka headers that carry it on."""
    came_from = trace.get_current_span(propagate.extract({"traceparent": cause} if cause else {})).get_span_context()
    links = [trace.Link(came_from)] if came_from.is_valid else []
    with trace.get_tracer("forecast").start_as_current_span("publish forecast", links=links, attributes=about):
        carrier: dict[str, str] = {}
        propagate.inject(carrier)
        yield [(k, v.encode()) for k, v in carrier.items()]
