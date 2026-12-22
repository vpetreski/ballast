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

/// Readings that may wait for a concentrator: about a second of its homes.
const READINGS: usize = 2 * PER_CONCENTRATOR;

/// Carries the world's news away without ever making it wait.
struct Wires {
    readings: Vec<mpsc::Sender<Reading>>,
    keeper: blocking::Sender<Ask>,
    links: Arc<Links>,
}

impl News for Wires {
    fn reading(&mut self, reading: Reading) {
        if self.readings[reading.home / PER_CONCENTRATOR]
            .try_send(reading)
            .is_err()
        {
            self.links
                .readings_dropped
                .fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        }
    }

    // The keeper is gone only while the process stops; the run is on disk and will be told after the start.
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

async fn run() -> Result<(), Box<dyn Error>> {
    let config = config::Config::from_env()?;
    let keys = identity::Keys::load(&config.keys)?;
    let messages = messages::Messages::new(keys.fleet, config.scenario.homes.clone());
    let keeper = Keeper::open(&config.data.join("edge.sqlite"), config.homes, messages)?;
    let island = keeper.island();
    let (links, status) = (Arc::new(Links::default()), Arc::new(Mutex::new(Status::default())));
    let exporters = telemetry::Exporters::start(&links, &status)?;

    let (ask, asks) = blocking::channel();
    let (decide, decided) = blocking::channel();
    let shared = Shared {
        endpoint: Endpoint::from_shared(format!("https://{}", config.gateway))?
            .tls_config(keys.tls)?
            .connect_timeout(Duration::from_secs(5))
            .http2_keep_alive_interval(Duration::from_secs(5))
            .keep_alive_timeout(Duration::from_secs(5))
            .keep_alive_while_idle(true),
        dispatch: keys.dispatch,
        island: island.clone(),
        keeper: ask.clone(),
        links: Arc::clone(&links),
        rated_power_w: config.scenario.homes.rated_power_w,
        districts: config.scenario.homes.districts,
    };
    let (mut frames, mut readings) = (Vec::new(), Vec::new());
    for (number, held) in keeper.held().chunks(PER_CONCENTRATOR).enumerate() {
        let (frame, frames_in) = mpsc::unbounded_channel::<Frame>();
        let (reading, readings_in) = mpsc::channel(READINGS);
        frames.push(frame);
        readings.push(reading);
        tokio::spawn(Concentrator::new(number, held.to_vec(), shared.clone(), frames_in, readings_in).run());
    }
    let send = move |frame: Frame| drop(frames[frame.home / PER_CONCENTRATOR].send(frame));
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
        // Everything else may be cut off at any moment; only a commit under way deserves to finish.
        drop(ask.send(Ask::Stop));
        keeper_stopped.await??;
        telemetry::info("stopped", &json!({}));
    }
    exporters.stop();
    Ok(ended?)
}
