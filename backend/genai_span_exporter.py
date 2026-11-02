"""OTLP span exporter wrapper that adds AI Center dashboard attributes at export time."""

from __future__ import annotations

from typing import Sequence

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from genai_telemetry import enrich_genai_span_attributes


class EnrichingSpanExporter(SpanExporter):
    """Delegate export after enriching GenAI span attribute maps."""

    def __init__(self, delegate: SpanExporter) -> None:
        self._delegate = delegate

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        enriched: list[ReadableSpan] = []
        for span in spans:
            attrs = dict(span.attributes or {})
            new_attrs = enrich_genai_span_attributes(attrs)
            if new_attrs is attrs:
                enriched.append(span)
                continue
            enriched.append(_replace_span_attributes(span, new_attrs))
        return self._delegate.export(enriched)

    def shutdown(self) -> None:
        self._delegate.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._delegate.force_flush(timeout_millis)


def _replace_span_attributes(span: ReadableSpan, attributes: dict) -> ReadableSpan:
    """Build a ReadableSpan copy with an updated attribute dict."""
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        events=span.events,
        links=span.links,
        kind=span.kind,
        status=span.status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )
