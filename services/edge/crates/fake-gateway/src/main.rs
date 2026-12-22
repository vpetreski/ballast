//! Stands in for the gateway and dispatch beside a real edge: arms every home, then prints what it heard once a second.

use std::{collections::BTreeMap, error::Error, path::Path, time::Duration};

use fake_gateway::{FakeGateway, arm};

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    let (gateway, address) = FakeGateway::start(Path::new("/keys"), "0.0.0.0:7421").await?;
    println!("listening on {address}");
    let (mut hellos, mut readings, mut repeated) = (0, 0, 0);
    // Joules by message id, so that a repetition does not count twice.
    let (mut evidence, mut meters) = (BTreeMap::new(), BTreeMap::new());
    loop {
        tokio::time::sleep(Duration::from_secs(1)).await;
        let heard = gateway.take();
        for home in heard.hellos.iter().flat_map(|hello| &hello.device_ids) {
            if !gateway.deliver(gateway.sign(&arm(home, 1, 1))) {
                println!("{home} left before its order");
            }
        }
        hellos += heard.hellos.len();
        readings += heard.readings.len();
        repeated += heard.arrivals.values().filter(|n| **n > 1).count();
        evidence.extend(
            heard
                .evidence
                .into_iter()
                .map(|e| ((e.device_id, e.from_us), e.delivered_j)),
        );
        meters.extend(
            heard
                .meters
                .into_iter()
                .map(|m| ((m.device_id, m.from_us), m.exported_j)),
        );
        println!(
            "hellos {hellos}, readings {readings}, acks {}, evidence {} ({} J), meters {} ({} J), repeated {repeated}, complaints {:?}",
            heard.acks.len(),
            evidence.len(),
            evidence.values().sum::<i64>(),
            meters.len(),
            meters.values().sum::<i64>(),
            heard.complaints,
        );
    }
}
