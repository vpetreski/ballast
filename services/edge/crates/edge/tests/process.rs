//! The real binary against a fake gateway: killed, cut off and lied to.
//!
//! Kafka is not reachable in these tests except in the last one, so each also shows that the homes do not need it.
#![allow(clippy::pedantic, clippy::unwrap_used, missing_docs)]

use std::{
    collections::BTreeSet,
    fs,
    path::PathBuf,
    process::{Child, Command as Process, Stdio},
    sync::atomic::{AtomicU32, Ordering::Relaxed},
    time::Duration,
};

use contracts::{device::AckOutcome, dispatch::Command, sim::ClockAnchor};
use fake_gateway::{FakeGateway, arm, provision};
use prost::Message as _;
use rdkafka::{
    ClientConfig, Message as _,
    consumer::{BaseConsumer, Consumer},
};
use serde_json::{Value, json};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpStream,
    time::{Instant, sleep},
};

/// Two concentrators, one of them not full.
const HOMES: usize = 120;
/// What one home exports in case B, from the energy in conformance/vectors/trip.json.
const JOULES: i64 = 114_739;

struct Rig {
    dir: PathBuf,
    gateway: FakeGateway,
    gateway_address: String,
    http: String,
    brokers: String,
    edge: Child,
}

impl Rig {
    async fn start(name: &str, brokers: &str) -> Self {
        let dir = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join(format!("{name}-{}", std::process::id()));
        fs::create_dir_all(dir.join("data")).unwrap();
        provision(&dir.join("keys"), HOMES).unwrap();
        let (gateway, address) = FakeGateway::start(&dir.join("keys"), "127.0.0.1:0").await.unwrap();
        let free = std::net::TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap();
        let (gateway_address, http, brokers) = (address.to_string(), free.to_string(), brokers.to_owned());
        let edge = spawn(&dir, &gateway_address, &http, &brokers);
        let rig = Self {
            dir,
            gateway,
            gateway_address,
            http,
            brokers,
            edge,
        };
        rig.is_up().await;
        rig
    }

    async fn is_up(&self) {
        eventually("the edge answers", || async {
            self.call("GET", "/v1/state", Value::Null).await.is_some()
        })
        .await;
        eventually("both concentrators are connected", || async {
            self.state().await["gateway"]["streams"] == 2 && self.gateway.heard().hellos.len() >= 2
        })
        .await;
    }

    async fn kill_and_start(&mut self) {
        let hellos = self.gateway.heard().hellos.len();
        self.edge.kill().unwrap();
        self.edge.wait().unwrap();
        self.edge = spawn(&self.dir, &self.gateway_address, &self.http, &self.brokers);
        self.is_up().await;
        eventually("the new process said hello", || async {
            self.gateway.heard().hellos.len() >= hellos + 2
        })
        .await;
    }

    async fn call(&self, method: &str, path: &str, body: Value) -> Option<(u16, Value)> {
        let body = if body.is_null() {
            String::new()
        } else {
            body.to_string()
        };
        let mut stream = TcpStream::connect(&self.http).await.ok()?;
        let request = format!(
            "{method} {path} HTTP/1.1\r\nhost: edge\r\nconnection: close\r\ncontent-type: application/json\r\ncontent-length: {}\r\n\r\n{body}",
            body.len()
        );
        stream.write_all(request.as_bytes()).await.ok()?;
        let mut answer = String::new();
        stream.read_to_string(&mut answer).await.ok()?;
        let (head, body) = answer.split_once("\r\n\r\n")?;
        Some((head.split(' ').nth(1)?.parse().ok()?, serde_json::from_str(body).ok()?))
    }

    async fn state(&self) -> Value {
        self.call("GET", "/v1/state", Value::Null).await.unwrap().1
    }

    async fn post(&self, path: &str, body: Value) -> u16 {
        self.call("POST", path, body).await.unwrap().0
    }

    async fn arm_everybody(&self) {
        for home in 1..=HOMES {
            let order = arm(&format!("home-{home:05}"), 1, 1);
            assert!(self.gateway.deliver(self.gateway.sign(&order)));
        }
        eventually("every home is armed", || async { self.state().await["armed"] == HOMES }).await;
    }

    fn outcome_of(&self, order: &Command) -> Vec<AckOutcome> {
        let acks = self.gateway.heard().acks;
        acks.iter()
            .filter(|a| (&a.device_id, a.epoch, a.version) == (&order.device_id, order.epoch, order.version))
            .map(|a| a.outcome())
            .collect()
    }

    fn assert_full_delivery(&self) {
        let heard = self.gateway.heard();
        assert_eq!(heard.complaints, Vec::<String>::new());
        for (delivered, who) in heard
            .evidence
            .iter()
            .map(|e| (e.delivered_j, &e.device_id))
            .chain(heard.meters.iter().map(|m| (m.exported_j, &m.device_id)))
        {
            assert!((delivered - JOULES).abs() < 250, "{who}: {delivered} J");
        }
    }
}

impl Drop for Rig {
    fn drop(&mut self) {
        let _ = self.edge.kill();
        let _ = self.edge.wait();
    }
}

fn spawn(dir: &std::path::Path, gateway: &str, http: &str, brokers: &str) -> Child {
    let log = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join("edge.log"))
        .unwrap();
    Process::new(env!("CARGO_BIN_EXE_edge"))
        .env("BALLAST_HOMES", HOMES.to_string())
        .env("BALLAST_KEYS", dir.join("keys"))
        .env("BALLAST_DATA", dir.join("data"))
        .env(
            "BALLAST_SCENARIO",
            concat!(env!("CARGO_MANIFEST_DIR"), "/../../../../scenario/island.toml"),
        )
        .env("GATEWAY_ADDR", gateway)
        .env("EDGE_HTTP", http)
        .env("KAFKA_BROKERS", brokers)
        .stdout(Stdio::from(log))
        .spawn()
        .unwrap()
}

async fn eventually<F: Future<Output = bool>>(what: &str, mut check: impl FnMut() -> F) {
    let deadline = Instant::now() + Duration::from_secs(60);
    while !check().await {
        assert!(Instant::now() < deadline, "never happened: {what}");
        sleep(Duration::from_millis(50)).await;
    }
}

const NOWHERE: &str = "127.0.0.1:1";

#[tokio::test(flavor = "multi_thread")]
async fn a_trip_is_delivered_measured_and_confirmed() {
    let rig = Rig::start("trip", NOWHERE).await;
    rig.arm_everybody().await;
    assert_eq!(rig.post("/v1/trips", json!({"case": "D"})).await, 400);
    assert_eq!(rig.post("/v1/trips", json!({"case": "B", "speed": 1000})).await, 400);
    assert_eq!(rig.post("/v1/trips", json!({"case": "B", "speed": 10})).await, 202);
    assert_eq!(rig.post("/v1/trips", json!({"case": "A"})).await, 409);
    assert_eq!(rig.post("/v1/faults", json!({"wrong_curve_share": 0.5})).await, 409);

    eventually("all evidence and meters arrived", || async {
        let heard = rig.gateway.heard();
        heard.evidence.len() >= HOMES && heard.meters.len() >= HOMES
    })
    .await;
    rig.assert_full_delivery();
    let heard = rig.gateway.heard();
    let lowest = heard.readings.iter().map(|r| r.frequency_uhz).min().unwrap();
    assert!((lowest - 49_195_178).abs() < 5_000, "live readings saw {lowest}");
    let e = &heard.evidence[0];
    assert_eq!((e.award_id.as_str(), e.epoch, e.version), ("award-1", 1, 1));

    eventually("the run is over and nothing is left unconfirmed", || async {
        let state = rig.state().await;
        state["trip"].is_null() && state["gateway"]["unconfirmed"] == 0 && state["clock"]["speed_milli"] == 1000
    })
    .await;
    assert_eq!(rig.gateway.heard().evidence.len(), HOMES);

    // At this speed a home speaks ten times a second. Nothing asked it to say less, so nothing may be missing but what
    // a busy machine was late for.
    let run = e.from_us - 5_000_000..e.from_us + 140_000_000;
    let heard = rig.gateway.heard();
    let told = heard
        .readings
        .iter()
        .filter(|r| run.contains(&(r.sequence * 1000)))
        .count();
    assert!(told >= 145 * HOMES * 8 / 10, "{told} of {} readings", 145 * HOMES);
}

#[tokio::test(flavor = "multi_thread")]
async fn a_home_armed_in_the_middle_of_a_trip_tells_only_its_own_part() {
    let rig = Rig::start("middle", NOWHERE).await;
    let order = |home: usize, version, power_limit_w| {
        let mut order = arm(&format!("home-{home:05}"), 1, version);
        order.curve.as_mut().unwrap().power_limit_w = power_limit_w;
        order
    };
    // The first forty before the trip, the last forty in the middle, and twenty of the first get a second order then.
    let give = |orders: Vec<Command>| {
        for order in orders {
            assert!(rig.gateway.deliver(rig.gateway.sign(&order)));
        }
    };
    give((1..=40).map(|home| order(home, 1, 4000)).collect());
    eventually("forty homes are armed", || async { rig.state().await["armed"] == 40 }).await;
    assert_eq!(rig.post("/v1/trips", json!({"case": "B", "speed": 10})).await, 202);
    eventually("the frequency has fallen", || async {
        rig.state().await["frequency_uhz"].as_i64().unwrap() < 49_300_000
    })
    .await;
    give((21..=40).map(|home| order(home, 2, 5000)).collect());
    give((81..=HOMES).map(|home| order(home, 1, 4000)).collect());
    eventually("all evidence and meters arrived", || async {
        let heard = rig.gateway.heard();
        heard.evidence.len() >= 80 && heard.meters.len() >= HOMES
    })
    .await;
    let heard = rig.gateway.heard();
    let began = heard.evidence.iter().map(|e| e.from_us).min().unwrap();
    for e in &heard.evidence {
        let home: usize = e.device_id[5..].parse().unwrap();
        let version = if (21..=40).contains(&home) { 2 } else { 1 };
        assert_eq!(e.version, version, "{}", e.device_id);
        assert_eq!(e.from_us > began, home > 20, "{} from {}", e.device_id, e.from_us);
        let meter = heard.meters.iter().find(|m| m.device_id == e.device_id).unwrap();
        assert_eq!((e.from_us, e.to_us), (meter.from_us, meter.to_us));
        let ends = |at: Option<&contracts::device::EvidenceSample>| at.unwrap().at_us;
        assert_eq!((ends(e.samples.first()), ends(e.samples.last())), (e.from_us, e.to_us));
        assert!((e.delivered_j - meter.exported_j).abs() < 250 && e.delivered_j > 10_000);
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn killed_at_any_moment_it_loses_nothing_and_doubles_nothing() {
    let mut rig = Rig::start("killed", NOWHERE).await;

    // Killed with acks that nobody confirmed: the orders hold, the acks come again, an older order stays refused.
    rig.gateway.confirm(false);
    rig.arm_everybody().await;
    rig.kill_and_start().await;
    eventually("still armed", || async { rig.state().await["armed"] == HOMES }).await;
    eventually("every ack came again", || async {
        (1..=HOMES).all(|h| rig.outcome_of(&arm(&format!("home-{h:05}"), 1, 1)).len() >= 2)
    })
    .await;
    rig.gateway.confirm(true);
    let older = arm("home-00007", 0, 9);
    assert!(rig.gateway.deliver(rig.gateway.sign(&older)));
    eventually("the older order is refused", || async {
        rig.outcome_of(&older) == [AckOutcome::RejectedStale]
    })
    .await;

    // Killed in the middle of the trip: the run is computed again and every home still tells the whole story.
    assert_eq!(rig.post("/v1/trips", json!({"case": "B", "speed": 10})).await, 202);
    sleep(Duration::from_secs(1)).await;
    assert!(!rig.state().await["trip"].is_null());
    rig.gateway.confirm(false);
    rig.kill_and_start().await;
    eventually("all evidence arrived", || async {
        rig.gateway.heard().evidence.len() >= HOMES
    })
    .await;

    // Killed with evidence that nobody confirmed: the very same evidence comes again, and after that never more.
    rig.kill_and_start().await;
    rig.gateway.confirm(true);
    eventually("nothing is left unconfirmed", || async {
        rig.state().await["gateway"]["unconfirmed"] == 0
    })
    .await;
    rig.assert_full_delivery();
    let heard = rig.gateway.heard();
    for home in 1..=HOMES {
        let id = format!("home-{home:05}");
        let mine: Vec<_> = heard.evidence.iter().filter(|e| e.device_id == id).collect();
        assert!(
            mine.len() >= 2 && mine.iter().all(|e| *e == mine[0]),
            "{id} told {} stories",
            mine.len()
        );
    }
    eventually("the run is over", || async { rig.state().await["trip"].is_null() }).await;
    rig.kill_and_start().await;
    sleep(Duration::from_secs(1)).await;
    let after = rig.gateway.heard();
    assert_eq!(
        (after.evidence.len(), after.meters.len()),
        (heard.evidence.len(), heard.meters.len())
    );
}

#[tokio::test(flavor = "multi_thread")]
async fn the_homes_hold_the_grid_while_the_gateway_is_dead() {
    let rig = Rig::start("cut", NOWHERE).await;
    rig.arm_everybody().await;
    rig.gateway.die();
    assert_eq!(rig.post("/v1/trips", json!({"case": "B", "speed": 10})).await, 202);
    // Physics that waited for the gateway would be behind most of the time. A busy machine is late once in a while, and at
    // this speed a tenth of a second is enough for that.
    let (looks, late) = (AtomicU32::new(0), AtomicU32::new(0));
    eventually("the run ended without the gateway", || async {
        let state = rig.state().await;
        assert_eq!(state["customers_cut_w"], 0);
        looks.fetch_add(1, Relaxed);
        if state["physics"]["behind_us"].as_i64().unwrap() >= 1_000_000 {
            late.fetch_add(1, Relaxed);
        }
        state["trip"].is_null()
    })
    .await;
    let (looks, late) = (looks.into_inner(), late.into_inner());
    assert!(late * 4 < looks, "behind the clock in {late} of {looks} looks");
    assert_eq!(rig.gateway.heard().evidence.len(), 0);
    let again = json!({"case": "B", "speed": 10});
    let refused = rig.call("POST", "/v1/trips", again.clone()).await.unwrap();
    assert_eq!(refused.0, 409, "{}", refused.1);
    rig.gateway
        .listen(&rig.dir.join("keys"), &rig.gateway_address)
        .await
        .unwrap();
    eventually("the evidence arrived afterwards", || async {
        let heard = rig.gateway.heard();
        heard.evidence.len() >= HOMES && heard.meters.len() >= HOMES
    })
    .await;
    rig.assert_full_delivery();
    eventually("another trip may start", || async {
        rig.post("/v1/trips", again.clone()).await == 202
    })
    .await;
}

#[tokio::test(flavor = "multi_thread")]
async fn forgeries_are_refused_liars_are_measured_and_readings_give_way() {
    let rig = Rig::start("faults", NOWHERE).await;
    let mut forged = rig.gateway.sign(&arm("home-00001", 5, 5));
    forged.signature[0] ^= 1;
    assert!(rig.gateway.deliver(forged));
    eventually("the forgery is refused", || async {
        rig.gateway
            .heard()
            .acks
            .iter()
            .any(|a| a.outcome() == AckOutcome::RejectedSignature && a.epoch == 0)
    })
    .await;
    assert_eq!(rig.state().await["armed"], 0);

    rig.arm_everybody().await;
    assert_eq!(rig.post("/v1/faults", json!({"lying_device": "home-99999"})).await, 400);
    let faults = json!({"lying_device": "home-00003", "clock_skew_device": "home-00004"});
    assert_eq!(rig.post("/v1/faults", faults).await, 200);
    assert_eq!(rig.post("/v1/trips", json!({"case": "B", "speed": 10})).await, 202);
    eventually("all evidence arrived", || async {
        let heard = rig.gateway.heard();
        heard.evidence.len() >= HOMES && heard.meters.len() >= HOMES
    })
    .await;
    let heard = rig.gateway.heard();
    let of = |id: &str| {
        let evidence = heard.evidence.iter().find(|e| e.device_id == id).unwrap();
        (evidence, heard.meters.iter().find(|m| m.device_id == id).unwrap())
    };
    let (lie, truth) = of("home-00003");
    assert!(
        lie.delivered_j * 10 > truth.exported_j * 14,
        "{} against {}",
        lie.delivered_j,
        truth.exported_j
    );
    let (skewed, right) = of("home-00004");
    assert_eq!(skewed.from_us - right.from_us, 30_000_000);
    assert_eq!(of("home-00005").0.from_us, right.from_us);

    let count = || rig.gateway.heard().readings.len();
    rig.gateway.slow_down(20_000);
    sleep(Duration::from_millis(500)).await;
    let before = count();
    sleep(Duration::from_secs(3)).await;
    assert!(
        count() - before < HOMES,
        "{} readings in 3 s from homes asked for one in 20 s",
        count() - before
    );

    // Another gateway has asked for nothing.
    let hellos = rig.gateway.heard().hellos.len();
    rig.gateway.die();
    eventually("the port is free again", || async {
        rig.gateway
            .listen(&rig.dir.join("keys"), &rig.gateway_address)
            .await
            .is_ok()
    })
    .await;
    eventually("both concentrators are back", || async {
        rig.gateway.heard().hellos.len() >= hellos + 2
    })
    .await;
    let (before, back) = (count(), Instant::now());
    eventually("every home speaks again", || async {
        let heard = rig.gateway.heard().readings;
        let homes: BTreeSet<_> = heard[before..].iter().map(|r| &r.device_id).collect();
        homes.len() == HOMES
    })
    .await;
    let waited = back.elapsed(); // taking turns, one in 20 or one in 10, they would need longer
    assert!(waited < Duration::from_secs(8), "{waited:?}");
}

/// `KAFKA_BROKERS=127.0.0.1:7492 cargo test -p edge --test process -- --ignored`, beside a fresh `./ballast up`: see the README.
#[tokio::test(flavor = "multi_thread")]
#[ignore = "needs Kafka"]
async fn the_clock_reaches_kafka_and_only_ever_moves_forward() {
    let brokers = std::env::var("KAFKA_BROKERS").expect("KAFKA_BROKERS");
    let began = std::time::UNIX_EPOCH.elapsed().unwrap().as_secs() as i64;
    let mut rig = Rig::start("clock", &brokers).await;
    let healthy = || async { rig.call("GET", "/healthz", Value::Null).await.unwrap().0 == 200 };
    eventually("healthy once the clock is published", healthy).await;
    assert_eq!(rig.post("/v1/trips", json!({"case": "A", "speed": 10})).await, 202);
    eventually("the run is over", || async { rig.state().await["trip"].is_null() }).await;
    rig.kill_and_start().await;
    let healthy = || async { rig.call("GET", "/healthz", Value::Null).await.unwrap().0 == 200 };
    eventually("healthy again", healthy).await;

    let consumer: BaseConsumer = ClientConfig::new()
        .set("bootstrap.servers", &brokers)
        .set("group.id", format!("edge-test-{}", std::process::id()))
        .set("auto.offset.reset", "earliest")
        .create()
        .unwrap();
    consumer.subscribe(&["sim.clock.v1"]).unwrap();
    let mut anchors = Vec::new();
    let mut quiet_at = Instant::now() + Duration::from_secs(20);
    while Instant::now() < quiet_at {
        // `None` can also mean that the group is still being formed.
        let Some(message) = consumer.poll(Duration::from_millis(100)) else {
            continue;
        };
        let message = message.unwrap();
        assert_eq!(message.key(), Some(b"clock".as_slice()));
        let anchor = ClockAnchor::decode(message.payload().unwrap()).unwrap();
        if anchor.meta.as_ref().unwrap().produced_at.unwrap().seconds >= began {
            anchors.push(anchor);
            quiet_at = Instant::now() + Duration::from_secs(3);
        }
    }
    let told: Vec<_> = anchors.iter().map(|a| (a.revision, a.speed_milli)).collect();
    assert_eq!(
        told,
        [(1, 1000), (2, 10_000), (3, 1000), (3, 1000)],
        "the last one repeated by the new process"
    );
    assert!(anchors.is_sorted_by_key(|a| a.anchor_scenario_us));
    assert_eq!(anchors[2].anchor_wall, anchors[3].anchor_wall);
}
