package io.vanja.ballast.ledger.adapter;

import io.opentelemetry.api.OpenTelemetry;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanContext;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.Scope;
import io.opentelemetry.context.propagation.TextMapGetter;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.jspecify.annotations.Nullable;
import org.springframework.stereotype.Component;

/**
 * Settlement is a trace of its own that links to the traces of the messages it settles. Written by
 * hand because a batch has many parents, which Spring's listener observation cannot express.
 */
@Component
class Tracing {
  private static final W3CTraceContextPropagator W3C = W3CTraceContextPropagator.getInstance();

  private final Tracer tracer;

  Tracing(OpenTelemetry telemetry) {
    this.tracer = telemetry.getTracer("ledger");
  }

  void linked(String name, List<ConsumerRecord<String, byte[]>> causes, Runnable work) {
    var builder = tracer.spanBuilder(name).setSpanKind(SpanKind.CONSUMER).setNoParent();
    builder.setAttribute("messaging.batch.message_count", causes.size());
    Set<SpanContext> links = new HashSet<>();
    for (var cause : causes) {
      SpanContext context =
          Span.fromContext(W3C.extract(Context.root(), cause, Header.TRACEPARENT)).getSpanContext();
      if (context.isValid() && links.add(context)) {
        builder.addLink(context);
      }
    }
    Span span = builder.startSpan();
    try (Scope _ = span.makeCurrent()) {
      work.run();
    } catch (RuntimeException e) {
      span.setStatus(StatusCode.ERROR).recordException(e);
      throw e;
    } finally {
      span.end();
    }
  }

  /** The current span as a header value, to be stored beside a message that is sent later. */
  @Nullable String traceparent() {
    Map<String, String> headers = new HashMap<>();
    W3C.inject(Context.current(), headers, Map::put);
    return headers.get("traceparent");
  }

  private enum Header implements TextMapGetter<ConsumerRecord<String, byte[]>> {
    TRACEPARENT;

    @Override
    public @Nullable String get(@Nullable ConsumerRecord<String, byte[]> record, String key) {
      var header = record == null ? null : record.headers().lastHeader(key);
      return header == null ? null : new String(header.value(), StandardCharsets.US_ASCII);
    }
  }
}
