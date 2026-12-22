//! The memory of the homes: one thread, one `SQLite` file, and one rule. Nothing is said to the gateway, to Kafka, to
//! the physics or to an operator before the disk has it.
//!
//! Requests are handled in batches: everything waiting shares one transaction, and only after its commit do the
//! consequences leave. A crash therefore loses only what nobody was told.

use std::{
    path::Path,
    sync::{Arc, atomic::Ordering::Relaxed, mpsc},
};

use contracts::{
    device::CommandAck,
    dispatch::Command,
    gateway::{ConnectRequest, connect_request::Frame as Content},
};
use prost::Message;
use rusqlite::{Connection, params};
use serde::{Deserialize, Serialize};
use tokio::sync::{oneshot, watch};

use crate::{
    clock::{self, Anchor},
    concentrator::Links,
    messages::{self, Messages},
    recorder::Recording,
    world::{Decided, Faults, Trip},
};

/// Everything about the island that is not about one home. One row on disk.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Island {
    pub anchor: Anchor,
    pub trip: Option<Trip>,
    pub faults: Faults,
}

/// A message that must reach Kafka. It is offered again until the gateway confirms its id.
#[derive(Clone, Debug, PartialEq)]
pub struct Frame {
    pub message_id: String,
    pub home: usize,
    pub content: Content,
}

pub enum Ask {
    /// A home has judged an order. `order` is there if it was accepted for the first time.
    Judged {
        home: usize,
        order: Option<Arc<Command>>,
        ack: CommandAck,
    },
    /// The gateway says Kafka has these.
    Confirmed(Vec<String>),
    /// Start a run at this speed; answers `None` while another one is running.
    Trip {
        case: island_core::Case,
        speed_milli: i64,
        reply: oneshot::Sender<Option<Trip>>,
    },
    /// Replace all faults; answers false while a run is running, because a run must be recomputable.
    Faults {
        faults: Faults,
        reply: oneshot::Sender<bool>,
    },
    Recorded(Recording),
    Finished {
        stored_j: Vec<f64>,
    },
    Stop,
}

/// What must happen once the disk has it.
enum Then {
    /// So many frames are off the disk.
    Settled(usize),
    Send(Frame),
    Tell(Decided),
    Show,
    ReplyTrip(oneshot::Sender<Option<Trip>>, Option<Trip>),
    ReplyFaults(oneshot::Sender<bool>, bool),
}

/// An accepted order and the scenario time from which the home obeys it.
pub type Accepted = (i64, usize, Arc<Command>);

pub struct Keeper {
    db: Connection,
    messages: Messages,
    links: Arc<Links>,
    island: watch::Sender<Island>,
    stored_j: Vec<f64>,
    held: Vec<Option<Arc<Command>>>,
    /// Every order on disk, oldest first; more than one per home if it changed during a run.
    pub orders: Vec<Accepted>,
}

/// Requests that share one commit. Enough for a whole fleet being armed, small enough to answer quickly.
const BATCH: usize = 1000;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

impl Keeper {
    /// Opens the memory, or starts it: every battery four fifths full, scenario time zero now.
    pub fn open(path: &Path, homes: usize, messages: Messages, links: Arc<Links>) -> Result<Self> {
        let db = Connection::open(path)?;
        db.pragma_update(None, "journal_mode", "wal")?;
        db.pragma_update(None, "synchronous", "full")?;
        db.pragma_update(None, "temp_store", "memory")?; // the root file system is read-only
        migrate(&db)?;

        let first = Island {
            anchor: Anchor::first(clock::wall_us()),
            trip: None,
            faults: Faults::default(),
        };
        db.execute(
            "insert or ignore into island values (1, ?1)",
            [serde_json::to_string(&first)?],
        )?;
        let island: String = db.query_row("select state from island", [], |row| row.get(0))?;

        db.execute_batch("begin")?;
        for home in 0..homes {
            db.prepare_cached("insert or ignore into homes values (?1, ?2)")?
                .execute(params![index(home), messages.capacity_j() * 0.8])?;
        }
        db.execute_batch("commit")?;
        let stored_j = db
            .prepare("select stored_j from homes where home < ?1 order by home")?
            .query_map([index(homes)], |row| row.get(0))?
            .collect::<rusqlite::Result<_>>()?;

        let orders = load_orders(&db, homes)?;
        let mut held = vec![None; homes];
        for (_, home, order) in &orders {
            held[*home] = Some(Arc::clone(order));
        }
        let unconfirmed: u32 = db.query_row("select count(*) from outbox", [], |row| row.get(0))?;
        links.unconfirmed.store(unconfirmed as usize, Relaxed);
        let island = watch::Sender::new(serde_json::from_str(&island)?);
        Ok(Self {
            db,
            messages,
            links,
            island,
            stored_j,
            held,
            orders,
        })
    }

    pub fn island(&self) -> watch::Receiver<Island> {
        self.island.subscribe()
    }

    pub fn stored_j(&self) -> &[f64] {
        &self.stored_j
    }

    pub fn held(&self) -> &[Option<Arc<Command>>] {
        &self.held
    }

    /// What the gateway must hear after a start: everything unconfirmed, and what each home is like now.
    pub fn unsaid(&self) -> Result<Vec<Frame>> {
        let mut frames = Vec::new();
        let mut rows = self
            .db
            .prepare("select message_id, home, frame from outbox where home < ?1")?;
        let mut rows = rows.query([index(self.stored_j.len())])?;
        while let Some(row) = rows.next()? {
            let (home, frame): (i64, Vec<u8>) = (row.get(1)?, row.get(2)?);
            let content = ConnectRequest::decode(frame.as_slice())?
                .frame
                .ok_or("empty frame in the outbox")?;
            frames.push(Frame {
                message_id: row.get(0)?,
                home: usize::try_from(home)?,
                content,
            });
        }
        let now_us = self.now_us();
        frames.extend((0..self.stored_j.len()).map(|home| self.state(home, now_us)));
        Ok(frames)
    }

    /// Serves until asked to stop. An error means the disk cannot be trusted, and the process must not go on.
    pub fn serve(
        mut self,
        asks: &mpsc::Receiver<Ask>,
        world: &mpsc::Sender<Decided>,
        send: impl Fn(Frame),
    ) -> Result<()> {
        while let Ok(first) = asks.recv() {
            let mut then = Vec::new();
            let mut stop = false;
            let mut island = self.island.borrow().clone();
            self.db.execute_batch("begin immediate")?;
            for ask in std::iter::once(first).chain(asks.try_iter()).take(BATCH) {
                stop |= matches!(ask, Ask::Stop);
                self.handle(ask, &mut island, &mut then)?;
            }
            if *self.island.borrow() != island {
                self.db
                    .execute("update island set state = ?1", [serde_json::to_string(&island)?])?;
                then.insert(0, Then::Show);
            }
            self.db.execute_batch("commit")?;
            for consequence in then {
                match consequence {
                    Then::Settled(frames) => drop(self.links.unconfirmed.fetch_sub(frames, Relaxed)),
                    Then::Send(frame) => send(frame),
                    // These receivers disappear only when the process is ending, or when a caller has hung up.
                    Then::Tell(decided) => drop(world.send(decided)),
                    Then::Show => drop(self.island.send_replace(island.clone())),
                    Then::ReplyTrip(reply, trip) => drop(reply.send(trip)),
                    Then::ReplyFaults(reply, done) => drop(reply.send(done)),
                }
            }
            if stop {
                return Ok(());
            }
        }
        Ok(())
    }

    fn handle(&mut self, ask: Ask, island: &mut Island, then: &mut Vec<Then>) -> Result<()> {
        let now_us = island.anchor.at(clock::wall_us());
        match ask {
            Ask::Judged { home, order, ack } => {
                if let Some(order) = order {
                    self.db
                        .prepare_cached("insert into orders values (?1, ?2, ?3, ?4, ?5) on conflict do nothing")?
                        .execute(params![
                            index(home),
                            order.epoch,
                            order.version,
                            now_us,
                            order.encode_to_vec()
                        ])?;
                    self.held[home] = Some(Arc::clone(&order));
                    then.push(Then::Tell(Decided::Order {
                        home,
                        from_us: now_us,
                        order,
                    }));
                    then.push(Then::Send(self.state(home, now_us)));
                }
                self.post(messages::ack(home, ack), then)?;
            }
            Ask::Confirmed(ids) => {
                let mut gone = 0;
                for id in ids {
                    gone += self
                        .db
                        .prepare_cached("delete from outbox where message_id = ?1")?
                        .execute([id])?;
                }
                then.push(Then::Settled(gone));
            }
            Ask::Trip { reply, .. } if island.trip.is_some() => then.push(Then::ReplyTrip(reply, None)),
            Ask::Trip {
                case,
                speed_milli,
                reply,
            } => {
                // Only the newest order of each home matters from here on.
                self.db.execute(
                    "delete from orders as o where exists (select 1 from orders n
                     where n.home = o.home and (n.epoch, n.version) > (o.epoch, o.version))",
                    [],
                )?;
                island.anchor = island.anchor.at_speed(speed_milli, clock::wall_us());
                let began_us = now_us.div_euclid(island_core::STEP_US) * island_core::STEP_US;
                let trip = Trip {
                    case,
                    began_us,
                    recorded_until_us: began_us,
                };
                island.trip = Some(trip);
                then.push(Then::Tell(Decided::Trip(trip)));
                then.push(Then::ReplyTrip(reply, Some(trip)));
            }
            Ask::Faults { faults, reply } => {
                let allowed = island.trip.is_none();
                if allowed {
                    island.faults = faults.clone();
                    then.push(Then::Tell(Decided::Faults(faults)));
                }
                then.push(Then::ReplyFaults(reply, allowed));
            }
            Ask::Recorded(recording) => {
                for home in 0..self.stored_j.len() {
                    if let Some(evidence) = self.messages.evidence(home, &recording, &island.faults) {
                        self.post(evidence, then)?;
                    }
                    self.post(self.messages.meter(home, &recording), then)?;
                }
                if let Some(trip) = &mut island.trip {
                    trip.recorded_until_us = recording.to_us;
                }
            }
            Ask::Finished { stored_j } => {
                for (home, stored) in stored_j.iter().enumerate() {
                    self.db
                        .prepare_cached("update homes set stored_j = ?2 where home = ?1")?
                        .execute(params![index(home), stored])?;
                }
                self.stored_j = stored_j;
                island.trip = None;
                island.anchor = island.anchor.at_speed(Anchor::REAL_TIME, clock::wall_us());
                then.extend((0..self.stored_j.len()).map(|home| Then::Send(self.state(home, now_us))));
            }
            Ask::Stop => {}
        }
        Ok(())
    }

    /// Writes a frame down and sends it after the commit.
    fn post(&self, frame: Frame, then: &mut Vec<Then>) -> Result<()> {
        let request = ConnectRequest {
            frame: Some(frame.content.clone()),
        };
        let new = self
            .db
            .prepare_cached("insert into outbox values (?1, ?2, ?3) on conflict do nothing")?
            .execute(params![frame.message_id, index(frame.home), request.encode_to_vec()])?;
        self.links.unconfirmed.fetch_add(new, Relaxed);
        then.push(Then::Send(frame));
        Ok(())
    }

    fn state(&self, home: usize, now_us: i64) -> Frame {
        self.messages
            .state(home, now_us, self.stored_j[home], self.held[home].as_deref())
    }

    fn now_us(&self) -> i64 {
        self.island.borrow().anchor.at(clock::wall_us())
    }
}

/// Oldest first, which is also from the lowest to the highest number: a home accepts nothing older than what it holds.
fn load_orders(db: &Connection, homes: usize) -> Result<Vec<Accepted>> {
    let mut rows =
        db.prepare("select from_us, home, command from orders where home < ?1 order by from_us, home, epoch, version")?;
    let mut rows = rows.query([index(homes)])?;
    let mut orders = Vec::new();
    while let Some(row) = rows.next()? {
        let (home, command): (i64, Vec<u8>) = (row.get(1)?, row.get(2)?);
        orders.push((
            row.get(0)?,
            usize::try_from(home)?,
            Arc::new(Command::decode(command.as_slice())?),
        ));
    }
    Ok(orders)
}

fn index(home: usize) -> i64 {
    i64::try_from(home).unwrap_or(i64::MAX)
}

/// Schema changes, oldest first. `user_version` counts the ones already applied.
const MIGRATIONS: [&str; 1] = ["
    create table island (id integer primary key check (id = 1), state text not null) strict;
    create table homes (home integer primary key, stored_j real not null) strict;
    create table orders (
        home integer not null, epoch integer not null, version integer not null,
        from_us integer not null, command blob not null,
        primary key (home, epoch, version)
    ) strict, without rowid;
    create table outbox (message_id text primary key, home integer not null, frame blob not null) strict;
"];

fn migrate(db: &Connection) -> Result<()> {
    let applied: u16 = db.query_row("select user_version from pragma_user_version", [], |row| row.get(0))?;
    for (n, change) in MIGRATIONS.iter().enumerate().skip(applied.into()) {
        db.execute_batch(&format!("begin; {change} pragma user_version = {}; commit;", n + 1))?;
    }
    Ok(())
}
