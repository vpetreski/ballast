//! One stream to the gateway, shared by about a hundred homes.
//!
//! Two kinds of traffic meet here. Live readings are worth something for a second: they are sent if there is room and
//! dropped if not. Everything else is kept and offered again until the gateway names its id in `Durable`.

use std::{
    collections::{BTreeSet, HashMap},
    ops::Range,
    sync::{
        Arc,
        atomic::{AtomicU64, AtomicUsize, Ordering::Relaxed},
        mpsc as blocking,
    },
    time::Duration,
};

use contracts::{
    common::Signed,
    device::{AckOutcome, CommandAck},
    dispatch::Command,
    gateway::{
        ConnectRequest, Hello, connect_request::Frame as Content, connect_response::Frame as Answer,
        device_gateway_service_client::DeviceGatewayServiceClient,
    },
};
use ed25519_dalek::VerifyingKey;
use futures_util::{StreamExt, TryStreamExt, stream};
use opentelemetry::KeyValue;
use sha2::{Digest, Sha256};
use tokio::{
    sync::{mpsc, watch},
    time::{Instant, sleep, sleep_until},
};
use tokio_stream::wrappers::ReceiverStream;
use tonic::{Request, Status, transport::Endpoint};

use crate::{
    clock,
    home::{self, Situation},
    keeper::{Ask, Frame, Island},
    messages, telemetry,
    world::Reading,
};

/// Frames waiting for the network: room for every home of the stream to speak at once, and little more. When it is full,
/// readings are dropped rather than aged.
const IN_FLIGHT: usize = 2 * home::PER_CONCENTRATOR;
/// Frames offered and not yet confirmed. After a trip every home has evidence at once; without this limit a slow
/// gateway would be asked for everything again and again, and get slower. One per home.
const WINDOW: usize = home::PER_CONCENTRATOR;
/// How long a frame may stay unconfirmed before its place goes to another and it queues again.
const PATIENCE: Duration = Duration::from_secs(10);
const FIRST_RETRY: Duration = Duration::from_millis(200);
const LONGEST_RETRY: Duration = Duration::from_secs(10);
/// Without a new request to slow down, the interval halves this often until it means nothing any more.
const RECOVERY: Duration = Duration::from_secs(10);

/// What all concentrators together are doing, for `/v1/state` and the metrics.
#[derive(Default)]
pub struct Links {
    pub connected: AtomicUsize,
    /// Frames on disk that Kafka is not known to have.
    pub unconfirmed: AtomicUsize,
    pub readings_sent: AtomicU64,
    pub readings_dropped: AtomicU64,
}

/// What a concentrator shares with the rest of the process.
#[derive(Clone)]
pub struct Shared {
    pub endpoint: Endpoint,
    pub dispatch: VerifyingKey,
    pub island: watch::Receiver<Island>,
    pub keeper: blocking::Sender<Ask>,
    pub links: Arc<Links>,
    pub rated_power_w: i32,
    pub districts: u32,
}

struct Pending {
    frame: Frame,
    /// When it may be offered. In the future while an offer waits for its answer.
    due: Instant,
}

pub struct Concentrator {
    id: String,
    homes: Range<usize>,
    held: Vec<Option<Arc<Command>>>,
    can_sell: Vec<bool>,
    shared: Shared,
    frames: mpsc::UnboundedReceiver<Frame>,
    readings: mpsc::Receiver<Vec<Reading>>,
    pending: HashMap<String, Pending>,
    /// The same frames by the time of their next offer.
    offers: BTreeSet<(Instant, String)>,
    interval: Interval,
}

impl Concentrator {
    pub fn new(
        number: usize,
        (held, can_sell): (Vec<Option<Arc<Command>>>, Vec<bool>),
        shared: Shared,
        frames: mpsc::UnboundedReceiver<Frame>,
        readings: mpsc::Receiver<Vec<Reading>>,
    ) -> Self {
        let first = number * home::PER_CONCENTRATOR;
        Self {
            id: format!("concentrator-{:03}", number + 1),
            homes: first..first + held.len(),
            held,
            can_sell,
            shared,
            frames,
            readings,
            pending: HashMap::new(),
            offers: BTreeSet::new(),
            interval: Interval::new(),
        }
    }

    /// Stays connected for as long as the process lives.
    pub async fn run(mut self) {
        let mut failures = 0;
        loop {
            let mut answered = false;
            let reason = match self.session(&mut answered).await {
                Ok(()) => "the gateway closed the stream".to_owned(),
                Err(e) => telemetry::reason(&*e),
            };
            if answered {
                failures = 0;
            }
            // Once per outage: a hundred concentrators repeating themselves would bury everything else.
            if failures == 0 {
                telemetry::warn(
                    "stream lost",
                    &serde_json::json!({"concentrator": self.id, "reason": reason}),
                );
            }
            sleep(backoff(failures, fastrand::f64())).await;
            failures += 1;
        }
    }

    async fn session(&mut self, answered: &mut bool) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
        let channel = self.shared.endpoint.connect().await?;
        let (out, requests) = mpsc::channel(IN_FLIGHT);
        let hello = Hello {
            concentrator_id: self.id.clone(),
            device_ids: self.homes.clone().map(home::device_id).collect(),
        };
        out.try_send(ConnectRequest {
            frame: Some(Content::Hello(hello)),
        })?;

        // A server may keep its response headers until it has something to say, so the call and its answers are one
        // stream that is polled beside the sending. Awaiting the call first would wait for a peer that waits for us.
        let mut client = DeviceGatewayServiceClient::new(channel);
        let call = async move {
            client
                .connect(Request::new(ReceiverStream::new(requests)))
                .await
                .map(tonic::Response::into_inner)
        };
        let mut answers = Box::pin(stream::once(call).try_flatten());

        let _connected = Counted::new(&self.shared.links);
        while self.readings.try_recv().is_ok() {} // from before the stream was there
        self.interval = Interval::new(); // and so is what the last gateway asked for
        self.offer_everything_again();

        loop {
            let next_offer = self.next_offer();
            tokio::select! {
                biased;
                answer = answers.next() => match answer {
                    None => return Ok(()),
                    Some(answer) => {
                        let frame = answer?.frame;
                        *answered = true;
                        self.hear(frame)?;
                    }
                },
                Some(frame) = self.frames.recv() => self.keep(frame),
                room = async { sleep_until(next_offer.unwrap_or_else(Instant::now)).await; out.reserve().await }, if next_offer.is_some() => {
                    if let Some(content) = self.offer() {
                        room?.send(ConnectRequest { frame: Some(content) });
                    }
                }
                Some(readings) = self.readings.recv() => for reading in &readings {
                    self.pass_on(reading, &out);
                },
            }
        }
    }

    fn hear(&mut self, answer: Option<Answer>) -> Result<(), Status> {
        match answer {
            Some(Answer::Command(order)) => self.judge(&order),
            Some(Answer::Durable(durable)) => {
                for id in &durable.message_ids {
                    self.forget(id);
                }
                self.ask(Ask::Confirmed(durable.message_ids))
            }
            Some(Answer::SlowDown(slow)) => {
                self.interval.slow_down(slow.min_interval_ms, Instant::now());
                Ok(())
            }
            None => Ok(()), // a kind of frame this version does not know
        }
    }

    fn judge(&mut self, envelope: &Signed) -> Result<(), Status> {
        let Some(home) = home::index_of(&envelope.device_id).filter(|home| self.homes.contains(home)) else {
            telemetry::warn(
                "order for a home that is not here",
                &serde_json::json!({"device_id": envelope.device_id}),
            );
            return Ok(());
        };
        let mine = home - self.homes.start;
        let device_id = home::device_id(home);
        let now_us = {
            let island = self.shared.island.borrow();
            island.anchor.at(clock::wall_us()) + island.faults.skew_us(&device_id)
        };
        let verdict = home::judge(
            envelope,
            &self.shared.dispatch,
            &Situation {
                device_id: &device_id,
                now_us,
                rated_power_w: self.shared.rated_power_w,
                can_sell: self.can_sell[mine],
                held: self.held[mine].as_deref(),
            },
        );
        // The same order and the same answer always make the same id. A forged order has no number worth repeating.
        let number = if verdict.outcome == AckOutcome::RejectedSignature {
            hex::encode(&Sha256::digest([envelope.payload.as_slice(), &envelope.signature].concat())[..8])
        } else {
            format!("{}-{}", verdict.order.epoch, verdict.order.version)
        };
        let message_id = format!("ack-{device_id}-{number}-{}", verdict.outcome as i32);
        let ack = CommandAck {
            meta: Some(messages::meta(message_id, now_us)),
            device_id,
            award_id: verdict.order.award_id.clone(),
            epoch: verdict.order.epoch,
            version: verdict.order.version,
            outcome: verdict.outcome.into(),
        };
        let order = verdict.is_new.then(|| Arc::new(verdict.order));
        if let Some(order) = &order {
            // The stream to a home carries no trace context, so this step is found by the award it is about.
            telemetry::traceparent(
                "accept order",
                vec![KeyValue::new("ballast.award_id", order.award_id.clone())],
            );
            self.held[mine] = Some(Arc::clone(order));
        }
        self.ask(Ask::Judged { home, order, ack })
    }

    fn ask(&self, ask: Ask) -> Result<(), Status> {
        self.shared
            .keeper
            .send(ask)
            .map_err(|_| Status::cancelled("shutting down"))
    }

    /// Takes over a frame that must arrive. A newer state of a home replaces the one still waiting.
    fn keep(&mut self, frame: Frame) {
        if let Content::State(state) = &frame.content {
            self.can_sell[frame.home - self.homes.start] = state.stored_j > state.household_floor_j;
            let older = self
                .pending
                .iter()
                .find(|(_, p)| p.frame.home == frame.home && matches!(p.frame.content, Content::State(_)))
                .map(|(id, _)| id.clone());
            if let Some(id) = older {
                self.forget(&id);
            }
        }
        self.forget(&frame.message_id);
        let due = Instant::now();
        self.offers.insert((due, frame.message_id.clone()));
        self.pending.insert(frame.message_id.clone(), Pending { frame, due });
    }

    fn forget(&mut self, message_id: &str) {
        if let Some((id, pending)) = self.pending.remove_entry(message_id) {
            self.offers.remove(&(pending.due, id));
        }
    }

    fn offer_everything_again(&mut self) {
        let now = Instant::now();
        self.offers = self.pending.keys().map(|id| (now, id.clone())).collect();
        for pending in self.pending.values_mut() {
            pending.due = now;
        }
    }

    /// When the next offer may leave: when its time comes, or if too many are open, when the oldest of those gives up.
    fn next_offer(&self) -> Option<Instant> {
        let mut open = self.offers.range((Instant::now(), String::new())..);
        let next = if open.clone().count() < WINDOW {
            self.offers.first()
        } else {
            open.next()
        };
        next.map(|(due, _)| *due)
    }

    /// The frame that has waited longest, already queued again in case nobody confirms it.
    fn offer(&mut self) -> Option<Content> {
        let (_, id) = self.offers.pop_first()?;
        let pending = self.pending.get_mut(&id)?;
        pending.due = Instant::now() + PATIENCE;
        self.offers.insert((pending.due, id));
        Some(pending.frame.content.clone())
    }

    fn pass_on(&mut self, reading: &Reading, out: &mpsc::Sender<ConnectRequest>) {
        let speed_milli = self.shared.island.borrow().anchor.speed_milli;
        let nth = one_in(self.interval.now(Instant::now()), speed_milli, self.homes.len());
        let sent = is_its_turn(reading, nth)
            && out.try_reserve().is_ok_and(|room| {
                room.send(ConnectRequest {
                    frame: Some(messages::reading(reading, self.shared.districts)),
                });
                true
            });
        if sent {
            self.shared.links.readings_sent.fetch_add(1, Relaxed);
        } else {
            self.shared.links.readings_dropped.fetch_add(1, Relaxed);
        }
    }
}

/// Which share of its readings a home sends to keep this interval: one in so many. The homes take turns, so a slower
/// stream shows fewer homes each second and not silence. At least one of them speaks in every second of the island.
fn one_in(interval: Duration, speed_milli: i64, homes: usize) -> i64 {
    let island_ms = i64::try_from(interval.as_millis())
        .unwrap_or(i64::MAX)
        .saturating_mul(speed_milli)
        / 1000;
    (island_ms.saturating_add(999) / 1000).clamp(1, i64::try_from(homes).unwrap_or(i64::MAX).max(1))
}

/// A home has one reading per second, so the second and its number say whose turn it is.
fn is_its_turn(reading: &Reading, nth: i64) -> bool {
    (reading.sequence / 1000 + i64::try_from(reading.home).unwrap_or(0)) % nth == 0
}

/// The time a home must let pass between two readings: none, unless the gateway asks for it.
struct Interval {
    asked: Duration,
    since: Instant,
}

impl Interval {
    fn new() -> Self {
        Self {
            asked: Duration::ZERO,
            since: Instant::now(),
        }
    }

    fn slow_down(&mut self, min_interval_ms: i32, now: Instant) {
        let asked = Duration::from_millis(u64::try_from(min_interval_ms).unwrap_or(0));
        // The gateway may ask for less than what is still in force; the slower one wins until it has decayed. Zero is
        // no request but the end of one.
        let still = if asked.is_zero() { asked } else { self.now(now) };
        *self = Self {
            asked: asked.max(still).min(Duration::from_mins(1)),
            since: now,
        };
    }

    fn now(&self, now: Instant) -> Duration {
        let halvings = u32::try_from((now - self.since).as_secs() / RECOVERY.as_secs()).unwrap_or(u32::MAX);
        self.asked
            .checked_div(1_u32.checked_shl(halvings).unwrap_or(0))
            .unwrap_or_default()
    }
}

/// Waits of random length, twice as long at most after each failure: a restarted gateway must not meet all its
/// concentrators in the same instant. `luck` is between 0 and 1.
fn backoff(failures: u32, luck: f64) -> Duration {
    FIRST_RETRY
        .saturating_mul(1 << failures.min(10))
        .min(LONGEST_RETRY)
        .mul_f64(luck)
}

/// Counts a stream while it is open, however it ends.
struct Counted(Arc<Links>);

impl Counted {
    fn new(links: &Arc<Links>) -> Self {
        links.connected.fetch_add(1, Relaxed);
        Self(Arc::clone(links))
    }
}

impl Drop for Counted {
    fn drop(&mut self) {
        self.0.connected.fetch_sub(1, Relaxed);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{clock::Anchor, home::tests as orders, world::Faults};

    #[tokio::test]
    async fn an_order_that_comes_before_anything_else_is_judged_by_what_the_battery_holds() {
        let island = Island {
            anchor: Anchor::first(clock::wall_us()),
            trip: None,
            faults: Faults::default(),
        };
        let (keeper, asked) = blocking::channel();
        let shared = Shared {
            endpoint: Endpoint::from_static("https://nowhere"),
            dispatch: orders::key().verifying_key(),
            island: watch::channel(island).1,
            keeper,
            links: Arc::default(),
            rated_power_w: 5000,
            districts: 20,
        };
        let homes = (vec![None, None], vec![true, false]);
        let (frames, readings) = (mpsc::unbounded_channel().1, mpsc::channel(1).1);
        let mut concentrator = Concentrator::new(0, homes, shared, frames, readings);
        for home in 0..2 {
            concentrator.judge(&orders::signed(&orders::arm(home, 1, 1))).unwrap();
        }
        let outcomes: Vec<_> = asked
            .try_iter()
            .map(|ask| match ask {
                Ask::Judged { ack, .. } => ack.outcome(),
                _ => AckOutcome::Unspecified,
            })
            .collect();
        assert_eq!(outcomes, [AckOutcome::Accepted, AckOutcome::RejectedCapacity]);
    }

    #[tokio::test]
    async fn slowing_down_wears_off() {
        let start = Instant::now();
        let mut interval = Interval::new();
        interval.slow_down(4000, start);
        let after = |s| start + Duration::from_secs(s);
        assert_eq!(interval.now(after(9)), Duration::from_secs(4));
        assert_eq!(interval.now(after(10)), Duration::from_secs(2));
        interval.slow_down(500, after(10));
        assert_eq!(
            interval.now(after(10)),
            Duration::from_secs(2),
            "a milder request does not speed homes up"
        );
        assert_eq!(interval.now(after(1000)), Duration::ZERO);
        interval.slow_down(4000, after(1000));
        interval.slow_down(0, after(1009));
        assert_eq!(
            interval.now(after(1009)),
            Duration::ZERO,
            "zero means that the gateway keeps up again"
        );
    }

    #[test]
    fn a_slower_stream_shows_fewer_homes_and_is_never_silent() {
        let spoken = |interval_ms, speed_milli, second: i64| -> Vec<usize> {
            let nth = one_in(Duration::from_millis(interval_ms), speed_milli, 50);
            (100..150)
                .filter(|&home| {
                    let reading = Reading {
                        home,
                        at_us: 0,
                        sequence: second * 1000 + 7,
                        frequency_uhz: 0,
                        power_w: 0,
                        stored_j: 0,
                    };
                    is_its_turn(&reading, nth)
                })
                .collect()
        };
        // Asked for one reading in this many milliseconds, at this speed: so many of the 50 homes speak each second.
        for (interval_ms, speed_milli, homes) in [
            (0, 10_000, 50),
            (100, 10_000, 50),
            (200, 10_000, 25),
            (1000, 10_000, 5),
            (2000, 1000, 25),
            (60_000, 10_000, 1),
        ] {
            let mut all = BTreeSet::new();
            for second in 0..50 {
                let now = spoken(interval_ms, speed_milli, second);
                assert_eq!(
                    now.len(),
                    homes,
                    "{interval_ms} ms at speed {speed_milli}, second {second}"
                );
                all.extend(now);
            }
            assert_eq!(all.len(), 50, "every home has its turn");
        }
    }

    #[test]
    fn backoff_grows_and_stays_bounded() {
        assert_eq!(backoff(0, 1.0), FIRST_RETRY);
        assert_eq!(backoff(3, 1.0), FIRST_RETRY * 8);
        assert_eq!(backoff(60, 1.0), LONGEST_RETRY);
        assert_eq!(backoff(60, 0.0), Duration::ZERO);
    }
}
