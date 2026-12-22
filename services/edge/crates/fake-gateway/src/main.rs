//! Stands in for the gateway and dispatch beside a real edge: arms every home, then prints what it hears once a second.

use std::{error::Error, path::Path, time::Duration};

use fake_gateway::{FakeGateway, arm};

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    let (gateway, address) = FakeGateway::start(Path::new("/keys"), "0.0.0.0:7421").await?;
    println!("listening on {address}");
    let mut greeted = 0;
    loop {
        tokio::time::sleep(Duration::from_secs(1)).await;
        let heard = gateway.heard();
        for home in heard.hellos.iter().skip(greeted).flat_map(|hello| &hello.device_ids) {
            if !gateway.deliver(gateway.sign(&arm(home, 1, 1))) {
                println!("{home} left before its order");
            }
        }
        greeted = heard.hellos.len();
        let sum = |joules: &mut dyn Iterator<Item = i64>| joules.sum::<i64>();
        println!(
            "streams {greeted}, readings {}, states {}, acks {}, evidence {} ({} J), meters {} ({} J), repeated {}, complaints {:?}",
            heard.readings.len(),
            heard.states.len(),
            heard.acks.len(),
            heard.evidence.len(),
            sum(&mut heard.evidence.iter().map(|e| e.delivered_j)),
            heard.meters.len(),
            sum(&mut heard.meters.iter().map(|m| m.exported_j)),
            heard.arrivals.values().filter(|n| **n > 1).count(),
            heard.complaints,
        );
    }
}
