//! The island and its homes, as one process. See `README.md` for the picture.
#![allow(missing_docs)]

mod clock;
mod concentrator;
mod config;
mod home;
mod http;
mod identity;
mod kafka;
mod keeper;
mod messages;
mod recorder;
mod telemetry;
mod world;

use std::{
    error::Error,
    process::ExitCode,
    sync::{Arc, Mutex, atomic::AtomicBool, mpsc as blocking},
    thread,
    time::Duration,
};

use contracts::dispatch::Command;
use serde_json::json;
use tokio::{
    net::TcpListener,
    signal::unix::{SignalKind, signal},
    sync::mpsc,
};
use tonic::transport::Endpoint;

use concentrator::{Concentrator, Links, Shared};
use home::PER_CONCENTRATOR;
use keeper::{Ask, Frame, Keeper};
use recorder::Recording;
use world::{Decided, News, Reading, Status, World};

/// Moments that may wait for a concentrator before their readings are dropped.
const MOMENTS: usize = 100;

/// Carries the world's news away without ever making it wait.
struct Wires {
    readings: Vec<mpsc::Sender<Vec<Reading>>>,
    keeper: blocking::Sender<Ask>,
    links: Arc<Links>,
}

impl News for Wires {
    // Neighbours speak in the same millisecond, so one hand-over usually serves them all.
    fn readings(&mut self, readings: Vec<Reading>) {
        for together in readings.chunk_by(|a, b| a.home / PER_CONCENTRATOR == b.home / PER_CONCENTRATOR) {
            if self.readings[together[0].home / PER_CONCENTRATOR]
                .try_send(together.to_vec())
                .is_err()
            {
                self.links
                    .readings_dropped
                    .fetch_add(together.len() as u64, std::sync::atomic::Ordering::Relaxed);
            }
        }
    }

    // The keeper is gone only while the process stops; the run is on disk and will be told after the start.
    fn in_force(&mut self, home: usize, order: &Command, from_us: i64) {
        let rank = (order.epoch, order.version);
        drop(self.keeper.send(Ask::InForce { home, rank, from_us }));
    }

    fn recorded(&mut self, recording: Recording) {
        drop(self.keeper.send(Ask::Recorded(recording)));
    }

    fn finished(&mut self, stored_j: Vec<f64>) {
        drop(self.keeper.send(Ask::Finished { stored_j }));
    }
}

#[tokio::main]
async fn main() -> ExitCode {
    match run().await {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            telemetry::error("cannot run", &json!({"reason": telemetry::reason(&*e)}));
            ExitCode::FAILURE
        }
    }
}

/// Starts one task per hundred homes. Returns the way in for frames that must arrive, and one for each task's readings.
fn start_concentrators(keeper: &Keeper, shared: &Shared) -> (impl Fn(Frame) + use<>, Vec<mpsc::Sender<Vec<Reading>>>) {
    let (mut frames, mut readings) = (Vec::new(), Vec::new());
    let homes = keeper.held().chunks(PER_CONCENTRATOR);
    for (number, (held, can_sell)) in homes.zip(keeper.can_sell().chunks(PER_CONCENTRATOR)).enumerate() {
        let (frame, frames_in) = mpsc::unbounded_channel::<Frame>();
        let (reading, readings_in) = mpsc::channel(MOMENTS);
        frames.push(frame);
        readings.push(reading);
        let homes = (held.to_vec(), can_sell.to_vec());
        tokio::spawn(Concentrator::new(number, homes, shared.clone(), frames_in, readings_in).run());
    }
    (
        move |frame: Frame| drop(frames[frame.home / PER_CONCENTRATOR].send(frame)),
        readings,
    )
}

async fn run() -> Result<(), Box<dyn Error>> {
    let config = config::Config::from_env()?;
    let keys = identity::Keys::load(&config.keys)?;
    let messages = messages::Messages::new(keys.fleet, config.scenario.homes.clone());
    let (links, status) = (Arc::new(Links::default()), Arc::new(Mutex::new(Status::default())));
    let keeper = Keeper::open(
        &config.data.join("edge.sqlite"),
        config.homes,
        messages,
        Arc::clone(&links),
    )?;
    let island = keeper.island();
    let exporters = telemetry::Exporters::start(&links, &status)?;

    let (ask, asks) = blocking::channel();
    let (decide, decided) = blocking::channel();
    let shared = Shared {
        endpoint: Endpoint::from_shared(format!("https://{}", config.gateway))?
            .tls_config(keys.tls)?
            .connect_timeout(Duration::from_secs(5))
            .http2_keep_alive_interval(Duration::from_secs(5))
            .keep_alive_timeout(Duration::from_secs(10))
            .keep_alive_while_idle(true),
        dispatch: keys.dispatch,
        island: island.clone(),
        keeper: ask.clone(),
        links: Arc::clone(&links),
        rated_power_w: config.scenario.homes.rated_power_w,
        districts: config.scenario.homes.districts,
    };
    let (send, readings) = start_concentrators(&keeper, &shared);
    keeper.unsaid()?.into_iter().for_each(&send);

    let resumed = island.borrow().clone();
    let now_us = resumed.anchor.at(clock::wall_us());
    let mut world = World::new(
        config.scenario.clone(),
        now_us,
        keeper.stored_j(),
        resumed.faults.clone(),
        resumed.trip,
    );
    for (from_us, home, order) in &keeper.orders {
        world.hear(Decided::Order {
            home: *home,
            from_us: *from_us,
            order: Arc::clone(order),
        });
    }
    let mut wires = Wires {
        readings,
        keeper: ask.clone(),
        links: Arc::clone(&links),
    };
    let (watched, shown) = (island.clone(), Arc::clone(&status));
    thread::Builder::new()
        .name("world".into())
        .spawn(move || world::turn(world, &watched, &decided, &mut wires, &shown))?;

    let (stopped, mut keeper_stopped) = tokio::sync::oneshot::channel();
    thread::Builder::new().name("keeper".into()).spawn(move || {
        let end = keeper.serve(&asks, &decide, send).map_err(|e| telemetry::reason(&*e));
        drop(stopped.send(end));
    })?;

    let clock_published = Arc::new(AtomicBool::new(false));
    tokio::spawn(kafka::publish_clock(
        config.brokers,
        island.clone(),
        Arc::clone(&clock_published),
    ));
    let app = http::App {
        homes: config.homes,
        scenario: Arc::new(config.scenario),
        island,
        status,
        links,
        clock_published,
        keeper: ask.clone(),
    };
    let listener = TcpListener::bind(&config.http).await?;
    tokio::spawn(async move { axum::serve(listener, http::router(app)).await });
    telemetry::info(
        "running",
        &json!({"homes": config.homes, "scenario_us": now_us, "resumed_trip": resumed.trip}),
    );

    let mut terminate = signal(SignalKind::terminate())?;
    let mut interrupt = signal(SignalKind::interrupt())?;
    let ended = tokio::select! {
        ended = &mut keeper_stopped => ended?,
        _ = terminate.recv() => Ok(()),
        _ = interrupt.recv() => Ok(()),
    };
    if ended.is_ok() {
        // Let a commit under way finish. If it takes too long, being cut off is what the process is built for.
        drop(ask.send(Ask::Stop));
        match tokio::time::timeout(Duration::from_secs(5), keeper_stopped).await {
            Ok(end) => end??,
            Err(_) => telemetry::warn("stopping in the middle of a commit", &json!({})),
        }
        telemetry::info("stopped", &json!({}));
    }
    exporters.stop();
    Ok(ended?)
}
