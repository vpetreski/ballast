//! `contracts/proto` in Rust.
#![allow(clippy::all, clippy::pedantic)]

include!(concat!(env!("OUT_DIR"), "/all.rs"));

pub use ballast::{
    common::v1 as common, device::v1 as device, dispatch::v1 as dispatch, gateway::v1 as gateway, sim::v1 as sim,
};
