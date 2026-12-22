//! Publishes the scenario clock, the one topic this service writes itself.

use std::{
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering::Relaxed},
    },
    time::Duration,
};

use contracts::sim::ClockAnchor;
use opentelemetry::KeyValue;
use prost::Message;
use rdkafka::{
    ClientConfig,
    error::KafkaError,
    message::{Header, OwnedHeaders},
    producer::{FutureProducer, FutureRecord},
};
use tokio::{sync::watch, time::sleep};

use crate::{
    clock::{self, Anchor},
    keeper::Island,
    messages, telemetry,
};

/// Tells Kafka the newest anchor, after every start and every change, until Kafka has it. An anchor that was replaced
/// before it got through is skipped: only the highest revision means anything.
pub async fn publish_clock(brokers: String, mut island: watch::Receiver<Island>, published: Arc<AtomicBool>) {
    let producer: FutureProducer = match ClientConfig::new()
        .set("bootstrap.servers", &brokers)
        .set("enable.idempotence", "true")
        .set("message.timeout.ms", "5000")
        .create()
    {
        Ok(producer) => producer,
        Err(e) => {
            telemetry::error(
                "Kafka refuses its configuration",
                &serde_json::json!({"reason": e.to_string()}),
            );
            return;
        }
    };
    loop {
        let anchor = island.borrow_and_update().anchor;
        while let Err(e) = send(&producer, &anchor).await {
            telemetry::warn("clock not published yet", &serde_json::json!({"reason": e.to_string()}));
            sleep(Duration::from_secs(1)).await;
            if island.borrow().anchor != anchor {
                break;
            }
        }
        if island.borrow().anchor == anchor {
            published.store(true, Relaxed);
            telemetry::info(
                "clock published",
                &serde_json::json!({"revision": anchor.revision, "speed_milli": anchor.speed_milli}),
            );
            loop {
                if island.changed().await.is_err() {
                    return;
                }
                if island.borrow().anchor != anchor {
                    break;
                }
            }
        }
    }
}

async fn send(producer: &FutureProducer, anchor: &Anchor) -> Result<(), KafkaError> {
    let message = ClockAnchor {
        meta: Some(messages::meta(format!("clock-{}", anchor.revision), anchor.scenario_us)),
        anchor_wall: Some(clock::timestamp(anchor.wall_us)),
        anchor_scenario_us: anchor.scenario_us,
        speed_milli: anchor.speed_milli,
        revision: anchor.revision,
    };
    let payload = message.encode_to_vec();
    let mut headers = OwnedHeaders::new();
    let about = vec![
        KeyValue::new("revision", anchor.revision),
        KeyValue::new("speed_milli", anchor.speed_milli),
    ];
    if let Some(parent) = telemetry::traceparent("publish sim.clock.v1", about) {
        headers = headers.insert(Header {
            key: "traceparent",
            value: Some(&parent),
        });
    }
    let record = FutureRecord::to("sim.clock.v1")
        .key("clock")
        .payload(&payload)
        .headers(headers);
    producer
        .send(record, Duration::from_secs(5))
        .await
        .map(|_| ())
        .map_err(|(e, _)| e)
}
