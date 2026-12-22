//! Logs as JSON lines, and metrics and traces over OTLP when `OTEL_EXPORTER_OTLP_ENDPOINT` says where.

use std::{
    collections::HashMap,
    env,
    error::Error,
    io::Write,
    sync::{Arc, Mutex, atomic::Ordering::Relaxed},
};

use opentelemetry::{
    KeyValue, global,
    propagation::TextMapPropagator,
    trace::{TraceContextExt, Tracer},
};
use opentelemetry_otlp::{MetricExporter, SpanExporter};
use opentelemetry_sdk::{
    Resource, metrics::SdkMeterProvider, propagation::TraceContextPropagator, trace::SdkTracerProvider,
};
use serde_json::{Value, json};

use crate::{clock, concentrator::Links, world::Status};

pub fn info(msg: &str, fields: &Value) {
    log("info", msg, fields);
}

pub fn warn(msg: &str, fields: &Value) {
    log("warn", msg, fields);
}

pub fn error(msg: &str, fields: &Value) {
    log("error", msg, fields);
}

fn log(level: &str, msg: &str, fields: &Value) {
    let ts = clock::timestamp(clock::wall_us()).to_string();
    let mut line = json!({"ts": ts, "level": level, "service": "edge", "msg": msg});
    if let (Some(line), Some(fields)) = (line.as_object_mut(), fields.as_object()) {
        line.extend(fields.clone());
    }
    // Nobody left to read the logs is no reason to stop holding the grid.
    let _ = writeln!(std::io::stdout(), "{line}");
}

/// An error with everything that caused it: transport errors keep the useful part at the bottom.
pub fn reason(error: &dyn Error) -> String {
    let mut told = error.to_string();
    let mut cause = error.source();
    while let Some(deeper) = cause {
        told = format!("{told}: {deeper}");
        cause = deeper.source();
    }
    told
}

/// Keeps the exporters alive; `None` when nobody listens.
pub struct Exporters(Option<(SdkMeterProvider, SdkTracerProvider)>);

impl Exporters {
    pub fn start(links: &Arc<Links>, status: &Arc<Mutex<Status>>) -> Result<Self, Box<dyn Error>> {
        if env::var("OTEL_EXPORTER_OTLP_ENDPOINT").unwrap_or_default().is_empty() {
            return Ok(Self(None));
        }
        let resource = Resource::builder().with_service_name("edge").build();
        let metrics = SdkMeterProvider::builder()
            .with_resource(resource.clone())
            .with_periodic_exporter(MetricExporter::builder().with_tonic().build()?)
            .build();
        let traces = SdkTracerProvider::builder()
            .with_resource(resource)
            .with_batch_exporter(SpanExporter::builder().with_tonic().build()?)
            .build();
        global::set_meter_provider(metrics.clone());
        global::set_tracer_provider(traces.clone());
        observe(links, status);
        Ok(Self(Some((metrics, traces))))
    }

    pub fn stop(self) {
        if let Some((metrics, traces)) = self.0 {
            // Losing the last seconds of telemetry is acceptable; failing to stop is not.
            let _ = (metrics.shutdown(), traces.shutdown());
        }
    }
}

fn observe(links: &Arc<Links>, status: &Arc<Mutex<Status>>) {
    let meter = global::meter("edge");
    let gauge = |name: &'static str, unit: &'static str, read: fn(&Status) -> i64| {
        let status = Arc::clone(status);
        let _ = meter
            .i64_observable_gauge(name)
            .with_unit(unit)
            .with_callback(move |o| o.observe(status.lock().map_or(0, |s| read(&s)), &[]))
            .build();
    };
    gauge("edge.physics.behind", "us", |s| s.behind_us);
    gauge("edge.physics.step", "ns", |s| s.step_ns);
    gauge("edge.grid.frequency", "uHz", |s| s.frequency_uhz);
    gauge("edge.homes.armed", "{home}", |s| {
        i64::try_from(s.armed).unwrap_or(i64::MAX)
    });

    let l = Arc::clone(links);
    let _ = meter
        .u64_observable_counter("edge.readings")
        .with_callback(move |o| {
            o.observe(l.readings_sent.load(Relaxed), &[KeyValue::new("outcome", "sent")]);
            o.observe(l.readings_dropped.load(Relaxed), &[KeyValue::new("outcome", "dropped")]);
        })
        .build();
    let l = Arc::clone(links);
    let _ = meter
        .u64_observable_gauge("edge.frames.unconfirmed")
        .with_callback(move |o| o.observe(l.unconfirmed.load(Relaxed) as u64, &[]))
        .build();
    let l = Arc::clone(links);
    let _ = meter
        .u64_observable_gauge("edge.streams.connected")
        .with_callback(move |o| o.observe(l.connected.load(Relaxed) as u64, &[]))
        .build();
}

/// Starts a trace for a message about to be published and returns its W3C `traceparent`, if tracing is on.
pub fn traceparent(span: &'static str, attributes: Vec<KeyValue>) -> Option<String> {
    let tracer = global::tracer("edge");
    let span = tracer.span_builder(span).with_attributes(attributes).start(&tracer);
    let context = opentelemetry::Context::new().with_span(span);
    let mut carrier = HashMap::new();
    TraceContextPropagator::new().inject_context(&context, &mut carrier);
    carrier.remove("traceparent")
}
