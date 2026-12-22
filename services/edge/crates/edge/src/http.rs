//! The operator's side: health, a look at the island, the trip and the faults.

use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, Ordering::Relaxed},
    mpsc,
};

use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::StatusCode,
    routing::{get, post},
};
use island_core::{Case, Scenario};
use serde::Deserialize;
use serde_json::{Value, json};
use tokio::sync::{oneshot, watch};

use crate::{
    concentrator::Links,
    home,
    keeper::{Ask, Island},
    world::{Faults, RUN_US, Status},
};

/// Ten thousand homes need a few hundredths of a core at speed 1. Ten times that leaves room on a busy machine.
const FASTEST: f64 = 10.0;

#[derive(Clone)]
pub struct App {
    pub homes: usize,
    pub scenario: Arc<Scenario>,
    pub island: watch::Receiver<Island>,
    pub status: Arc<Mutex<Status>>,
    pub links: Arc<Links>,
    pub clock_published: Arc<AtomicBool>,
    pub keeper: mpsc::Sender<Ask>,
}

type Answer = (StatusCode, Json<Value>);

pub fn router(app: App) -> Router {
    Router::new()
        .route("/healthz", get(health))
        .route("/v1/state", get(state))
        .route("/v1/trips", post(trip))
        .route("/v1/faults", post(faults))
        .with_state(app)
}

fn refuse(code: StatusCode, why: impl Into<String>) -> Answer {
    (code, Json(json!({"error": why.into()})))
}

/// Healthy once every other service can know the scenario time. A gateway that is away is not our illness.
async fn health(State(app): State<App>) -> Answer {
    let ok = app.clock_published.load(Relaxed);
    let (code, status) = if ok {
        (StatusCode::OK, "ok")
    } else {
        (StatusCode::SERVICE_UNAVAILABLE, "starting")
    };
    (code, Json(json!({"status": status, "service": "edge"})))
}

async fn state(State(app): State<App>) -> Json<Value> {
    let status = app.status.lock().map_or_default(|s| *s);
    let island = app.island.borrow().clone();
    Json(json!({
        "homes": app.homes,
        "armed": status.armed,
        "frequency_uhz": status.frequency_uhz,
        "homes_w": status.homes_w,
        "customers_cut_w": status.customers_cut_w,
        "scenario_us": status.now_us,
        "clock": island.anchor,
        "trip": island.trip,
        "faults": island.faults,
        "gateway": {
            "streams": app.links.connected.load(Relaxed),
            "unconfirmed": app.links.unconfirmed.load(Relaxed),
            "readings_sent": app.links.readings_sent.load(Relaxed),
            "readings_dropped": app.links.readings_dropped.load(Relaxed),
        },
        "physics": {"behind_us": status.behind_us, "step_ns": status.step_ns},
    }))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct TripRequest {
    case: Letter,
    #[serde(default = "real_time")]
    speed: f64,
}

#[derive(Clone, Copy, Deserialize)]
enum Letter {
    A,
    B,
    C,
}

fn real_time() -> f64 {
    1.0
}

async fn trip(State(app): State<App>, body: Result<Json<TripRequest>, JsonRejection>) -> Answer {
    let Json(asked) = match body {
        Ok(body) => body,
        Err(e) => return refuse(StatusCode::BAD_REQUEST, e.body_text()),
    };
    if !(0.1..=FASTEST).contains(&asked.speed) {
        return refuse(
            StatusCode::BAD_REQUEST,
            format!("speed must be between 0.1 and {FASTEST}"),
        );
    }
    #[allow(clippy::cast_possible_truncation)] // checked just above
    let speed_milli = (asked.speed * 1000.0).round() as i64;
    let case = match asked.case {
        Letter::A => Case::A,
        Letter::B => Case::B,
        Letter::C => Case::C,
    };
    let (reply, answer) = oneshot::channel();
    if app
        .keeper
        .send(Ask::Trip {
            case,
            speed_milli,
            reply,
        })
        .is_err()
    {
        return refuse(StatusCode::SERVICE_UNAVAILABLE, "shutting down");
    }
    #[allow(clippy::cast_possible_truncation)] // seconds of a scenario
    let lead_us = (app.scenario.trip.at_s * 1e6) as i64;
    match answer.await {
        Ok(Some(trip)) => (
            StatusCode::ACCEPTED,
            Json(json!({
                "began_us": trip.began_us, "trips_at_us": trip.began_us + lead_us, "ends_at_us": trip.began_us + RUN_US,
            })),
        ),
        Ok(None) => refuse(StatusCode::CONFLICT, "a trip is already running"),
        Err(_) => refuse(StatusCode::SERVICE_UNAVAILABLE, "shutting down"),
    }
}

/// Replaces all switches: one that is left out is off.
async fn faults(State(app): State<App>, body: Result<Json<Faults>, JsonRejection>) -> Answer {
    let Json(faults) = match body {
        Ok(body) => body,
        Err(e) => return refuse(StatusCode::BAD_REQUEST, e.body_text()),
    };
    for device in [&faults.lying_device, &faults.clock_skew_device].into_iter().flatten() {
        if home::index_of(device).is_none_or(|home| home >= app.homes) {
            return refuse(StatusCode::BAD_REQUEST, format!("there is no {device}"));
        }
    }
    if !(0.0..=1.0).contains(&faults.wrong_curve_share) {
        return refuse(StatusCode::BAD_REQUEST, "wrong_curve_share must be between 0 and 1");
    }
    let (reply, answer) = oneshot::channel();
    if app
        .keeper
        .send(Ask::Faults {
            faults: faults.clone(),
            reply,
        })
        .is_err()
    {
        return refuse(StatusCode::SERVICE_UNAVAILABLE, "shutting down");
    }
    match answer.await {
        Ok(true) => (StatusCode::OK, Json(json!(faults))),
        Ok(false) => refuse(StatusCode::CONFLICT, "a trip is running"),
        Err(_) => refuse(StatusCode::SERVICE_UNAVAILABLE, "shutting down"),
    }
}
