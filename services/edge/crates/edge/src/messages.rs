//! Turns what the homes know into the messages of `contracts/proto`.

use contracts::{
    common::Meta,
    device::{CommandAck, DeviceHealth, DeviceState, Evidence, EvidenceSample, MeterReading, Reading},
    dispatch::Command,
    gateway::connect_request::Frame as Content,
};
use island_core::scenario::Homes;
use prost::Message;

use crate::{
    clock, home,
    identity::FleetKeys,
    keeper::Frame,
    recorder::Recording,
    world::{self, Faults},
};

pub fn meta(message_id: String, event_time_us: i64) -> Meta {
    let produced_at = Some(clock::timestamp(clock::wall_us()));
    Meta {
        message_id,
        event_time_us,
        produced_at,
        producer: "edge".to_owned(),
    }
}

pub fn reading(r: &world::Reading, districts: u32) -> Content {
    let device_id = home::device_id(r.home);
    Content::Reading(Reading {
        meta: Some(meta(format!("reading-{device_id}-{}", r.sequence), r.at_us)),
        device_id,
        district_id: home::district_id(r.home, districts),
        sequence: r.sequence,
        frequency_uhz: r.frequency_uhz,
        power_w: r.power_w,
        stored_j: r.stored_j,
    })
}

pub fn ack(home: usize, ack: CommandAck) -> Frame {
    let message_id = ack.meta.as_ref().map_or_default(|m| m.message_id.clone());
    Frame {
        message_id,
        home,
        content: Content::Ack(ack),
    }
}

/// Writes and signs what the homes and their meters say.
pub struct Messages {
    keys: FleetKeys,
    homes: Homes,
}

impl Messages {
    pub fn new(keys: FleetKeys, homes: Homes) -> Self {
        Self { keys, homes }
    }

    pub fn capacity_j(&self) -> f64 {
        self.homes.capacity_kwh * 3.6e6
    }

    fn floor_j(&self) -> f64 {
        self.capacity_j() * self.homes.household_floor
    }

    pub fn can_sell(&self, stored_j: f64) -> bool {
        stored_j > self.floor_j()
    }

    #[allow(clippy::cast_possible_truncation)] // joules of one battery
    pub fn state(&self, home: usize, now_us: i64, stored_j: f64, held: Option<&Command>) -> Frame {
        let device_id = home::device_id(home);
        let message_id = format!("state-{device_id}-{now_us}");
        let (armed_epoch, armed_version) = held.map_or((0, 0), |order| (order.epoch, order.version));
        let state = DeviceState {
            meta: Some(meta(message_id.clone(), now_us)),
            district_id: home::district_id(home, self.homes.districts),
            rated_power_w: self.homes.rated_power_w,
            capacity_j: self.capacity_j() as i64,
            stored_j: stored_j as i64,
            household_floor_j: self.floor_j() as i64,
            health: DeviceHealth::Ok.into(),
            armed_epoch,
            armed_version,
            device_id,
        };
        Frame {
            message_id,
            home,
            content: Content::State(state),
        }
    }

    /// The device's own account of what it did, if it held an order. The samples come from the same log.
    pub fn evidence(&self, home: usize, r: &Recording, faults: &Faults) -> Option<Frame> {
        let order = r.acting[home].as_ref()?;
        let device_id = home::device_id(home);
        let skew_us = faults.skew_us(&device_id);
        let lying = faults.lying_device.as_deref() == Some(&device_id);
        let claim = |truth: i64| if lying { truth * 3 / 2 } else { truth };

        let homes = r.acting.len();
        let since = r.since[home];
        let from_us = r.samples[since].0;
        let mine = r.power_w.iter().skip(since * homes + home).step_by(homes);
        let samples = r.samples[since..]
            .iter()
            .zip(mine)
            .map(|((at_us, frequency_uhz), power_w)| EvidenceSample {
                at_us: at_us + skew_us,
                frequency_uhz: *frequency_uhz,
                power_w: i32::try_from(claim(i64::from(*power_w))).unwrap_or(i32::MAX),
            });
        let message_id = format!("evidence-{device_id}-{from_us}");
        let meta = meta(message_id.clone(), r.to_us + skew_us);
        let evidence = Evidence {
            meta: Some(meta.clone()),
            device_id: device_id.clone(),
            district_id: home::district_id(home, self.homes.districts),
            award_id: order.award_id.clone(),
            epoch: order.epoch,
            version: order.version,
            from_us: from_us + skew_us,
            to_us: r.to_us + skew_us,
            delivered_j: claim(r.logged_j[home]),
            samples: samples.collect(),
        };
        let signed = self
            .keys
            .sign(format!("device:{device_id}"), device_id, meta, evidence.encode_to_vec());
        Some(Frame {
            message_id,
            home,
            content: Content::Evidence(signed),
        })
    }

    /// The meter's account of the same time. It has its own key, its own clock and no idea of what was ordered.
    pub fn meter(&self, home: usize, r: &Recording) -> Frame {
        let device_id = home::device_id(home);
        let from_us = r.samples[r.since[home]].0;
        let message_id = format!("meter-{device_id}-{from_us}");
        let meta = meta(message_id.clone(), r.to_us);
        let reading = MeterReading {
            meta: Some(meta.clone()),
            device_id: device_id.clone(),
            meter_id: format!("meter-{device_id}"),
            from_us,
            to_us: r.to_us,
            exported_j: r.metered_j[home],
        };
        let signed = self
            .keys
            .sign(format!("meter:{device_id}"), device_id, meta, reading.encode_to_vec());
        Frame {
            message_id,
            home,
            content: Content::Meter(signed),
        }
    }
}
