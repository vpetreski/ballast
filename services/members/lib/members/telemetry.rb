# frozen_string_literal: true

require "opentelemetry"
require "opentelemetry/metrics/global" # the metrics API alone does not define OpenTelemetry.meter_provider

require_relative "log"

module Members
  # Traces and metrics over OTLP/HTTP when a collector is named. Otherwise the API does nothing and the SDK is not loaded.
  module Telemetry
    TRACE_CONTEXT = OpenTelemetry::Trace::Propagation::TraceContext::TextMapPropagator.new

    module_function

    def start
      OpenTelemetry.logger = LOG
      return if ENV.fetch("OTEL_EXPORTER_OTLP_ENDPOINT", "").empty?

      require "opentelemetry-sdk"
      require "opentelemetry-metrics-sdk"
      require "opentelemetry-exporter-otlp"
      require "opentelemetry-exporter-otlp-metrics"
      OpenTelemetry::SDK.configure { it.service_name = "members" }
    end

    # Sends what is left. The SDK's providers can do this, the silent ones cannot.
    def stop
      [OpenTelemetry.tracer_provider, OpenTelemetry.meter_provider].each { it.shutdown(timeout: 2) if it.respond_to?(:shutdown) }
    end

    # A batch has many causes, so it is a trace of its own, linked to each of theirs once: a span keeps at most 128 links.
    def batch(messages, &)
      links = messages.filter_map { link(it.headers["traceparent"]) }.uniq { it.span_context.trace_id }
      attributes = { "messaging.system" => "kafka", "messaging.batch.message_count" => messages.size }
      tracer.in_span("project batch", links:, attributes:, kind: :consumer, &)
    end

    def request(env, route, &)
      parent = TRACE_CONTEXT.extract({ "traceparent" => env["HTTP_TRACEPARENT"] }.compact)
      OpenTelemetry::Context.with_current(parent) { tracer.in_span("GET #{route}", kind: :server, &) }
    end

    def count(outcome, messages)
      @messages ||= OpenTelemetry.meter_provider.meter("members").create_counter("members.messages", unit: "{message}")
      @messages.add(messages, attributes: { "outcome" => outcome })
    end

    def link(traceparent)
      return unless traceparent.is_a?(String)

      context = OpenTelemetry::Trace.current_span(TRACE_CONTEXT.extract({ "traceparent" => traceparent })).context
      OpenTelemetry::Trace::Link.new(context) if context.valid?
    end

    def tracer = OpenTelemetry.tracer_provider.tracer("members")
  end
end
