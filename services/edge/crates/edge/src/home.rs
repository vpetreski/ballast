//! One home: its name, and how it decides about an order.

use contracts::{
    common::Signed,
    device::AckOutcome,
    dispatch::{Command, CommandKind},
};
use ed25519_dalek::VerifyingKey;
use island_core::DroopCurve;
use prost::Message;

use crate::identity;

/// Homes behind one concentrator, and so in one stream.
pub const PER_CONCENTRATOR: usize = 100;

pub fn device_id(home: usize) -> String {
    format!("home-{:05}", home + 1)
}

pub fn index_of(device_id: &str) -> Option<usize> {
    let home = device_id.strip_prefix("home-")?.parse::<usize>().ok()?.checked_sub(1)?;
    (self::device_id(home) == device_id).then_some(home)
}

pub fn district_id(home: usize, districts: u32) -> String {
    format!("district-{:02}", (home + 1) % districts.max(1) as usize)
}

/// What the home knows when an order arrives.
pub struct Situation<'a> {
    pub device_id: &'a str,
    pub now_us: i64,
    pub rated_power_w: i32,
    /// Whether anything is left above the household's floor.
    pub can_sell: bool,
    /// The newest order it ever accepted.
    pub held: Option<&'a Command>,
}

/// The answer to an order. `order` is empty when the signature did not prove who wrote it.
#[derive(Debug, PartialEq)]
pub struct Verdict {
    pub outcome: AckOutcome,
    pub order: Command,
    /// Whether the home must store it: a repeated order is accepted again without being new.
    pub is_new: bool,
}

/// Nothing inside the payload is read, not even its version, before the signature over its bytes holds.
pub fn judge(order: &Signed, dispatch: &VerifyingKey, home: &Situation) -> Verdict {
    let no = |outcome, order| Verdict {
        outcome,
        order,
        is_new: false,
    };
    if !identity::is_from_dispatch(order, dispatch) {
        return no(AckOutcome::RejectedSignature, Command::default());
    }
    // Signed by dispatch but unreadable, or written for another home: not an order to this one.
    let order = match Command::decode(order.payload.as_slice()) {
        Ok(command) if command.device_id == home.device_id => command,
        _ => return no(AckOutcome::RejectedSignature, Command::default()),
    };
    if let Some(held) = home.held {
        if order == *held {
            return no(AckOutcome::Accepted, order);
        }
        if (order.epoch, order.version) <= (held.epoch, held.version) {
            return no(AckOutcome::RejectedStale, order);
        }
    }
    if order.until_us <= home.now_us {
        return no(AckOutcome::RejectedExpired, order);
    }
    let able = match order.kind() {
        CommandKind::Release => true,
        CommandKind::Arm => {
            home.can_sell && curve(&order).is_some_and(|c| c.is_valid() && c.power_limit_w <= home.rated_power_w)
        }
        CommandKind::Unspecified => false,
    };
    if !able {
        return no(AckOutcome::RejectedCapacity, order);
    }
    Verdict {
        outcome: AckOutcome::Accepted,
        order,
        is_new: true,
    }
}

pub fn curve(order: &Command) -> Option<DroopCurve> {
    order.curve.as_ref().map(|c| DroopCurve {
        nominal_uhz: c.nominal_uhz,
        deadband_uhz: c.deadband_uhz,
        full_at_uhz: c.full_at_uhz,
        power_limit_w: c.power_limit_w,
    })
}

#[cfg(test)]
pub mod tests {
    use contracts::dispatch;
    use ed25519_dalek::{Signer, SigningKey};
    use proptest::prelude::*;

    use super::*;

    pub fn arm(home: usize, epoch: i64, version: i64) -> Command {
        Command {
            device_id: device_id(home),
            award_id: "award-1".into(),
            kind: CommandKind::Arm.into(),
            epoch,
            version,
            until_us: 1_000_000_000,
            curve: Some(dispatch::DroopCurve {
                nominal_uhz: 50_000_000,
                deadband_uhz: 15_000,
                full_at_uhz: 500_000,
                power_limit_w: 4000,
            }),
            ..Command::default()
        }
    }

    pub fn key() -> SigningKey {
        SigningKey::from_bytes(&[7; 32])
    }

    pub fn signed(order: &Command) -> Signed {
        let payload = order.encode_to_vec();
        let signature = key().sign(&payload).to_bytes().to_vec();
        Signed {
            key_id: "dispatch".into(),
            payload,
            signature,
            device_id: order.device_id.clone(),
            ..Signed::default()
        }
    }

    fn outcome(order: &Signed, held: Option<&Command>) -> (AckOutcome, bool) {
        let home = Situation {
            device_id: "home-00001",
            now_us: 5,
            rated_power_w: 5000,
            can_sell: true,
            held,
        };
        let verdict = judge(order, &key().verifying_key(), &home);
        (verdict.outcome, verdict.is_new)
    }

    #[test]
    fn accepts_once_and_acknowledges_a_repetition() {
        let order = arm(0, 1, 1);
        assert_eq!(outcome(&signed(&order), None), (AckOutcome::Accepted, true));
        assert_eq!(outcome(&signed(&order), Some(&order)), (AckOutcome::Accepted, false));
    }

    #[test]
    fn refuses_with_the_reason() {
        let held = arm(0, 2, 3);
        let mut other_words = arm(0, 2, 3);
        other_words.award_id = "award-2".into();
        assert_eq!(outcome(&signed(&other_words), Some(&held)).0, AckOutcome::RejectedStale);

        let mut expired = arm(0, 3, 1);
        expired.until_us = 5;
        assert_eq!(outcome(&signed(&expired), Some(&held)).0, AckOutcome::RejectedExpired);

        let mut too_strong = arm(0, 3, 1);
        too_strong.curve.as_mut().unwrap().power_limit_w = 5001;
        assert_eq!(outcome(&signed(&too_strong), None).0, AckOutcome::RejectedCapacity);

        let mut no_kind = arm(0, 3, 1);
        no_kind.kind = 99;
        assert_eq!(outcome(&signed(&no_kind), None).0, AckOutcome::RejectedCapacity);

        assert_eq!(
            outcome(&signed(&arm(1, 3, 1)), None).0,
            AckOutcome::RejectedSignature,
            "an order for a neighbour"
        );
    }

    #[test]
    fn a_forged_order_is_not_even_read() {
        let mut forged = signed(&arm(0, 9, 9));
        forged.payload.push(0);
        let home = Situation {
            device_id: "home-00001",
            now_us: 5,
            rated_power_w: 5000,
            can_sell: true,
            held: None,
        };
        let verdict = judge(&forged, &key().verifying_key(), &home);
        assert_eq!(
            (verdict.outcome, verdict.order),
            (AckOutcome::RejectedSignature, Command::default())
        );

        let mut other_key = signed(&arm(0, 9, 9));
        other_key.key_id = "device:home-00001".into();
        assert_eq!(outcome(&other_key, None).0, AckOutcome::RejectedSignature);
    }

    proptest! {
        /// Lost, repeated and reordered orders: the home ends on the newest it ever saw and never steps back.
        #[test]
        fn the_newest_order_wins_in_any_arrival_order(arrivals in prop::collection::vec((0_i64..4, 0_i64..4), 1..40)) {
            let mut held: Option<Command> = None;
            for (epoch, version) in &arrivals {
                let order = arm(0, *epoch, *version);
                let before = held.as_ref().map(|h| (h.epoch, h.version));
                let (outcome, is_new) = outcome(&signed(&order), held.as_ref());
                prop_assert_eq!(is_new, before < Some((*epoch, *version)));
                prop_assert_eq!(outcome == AckOutcome::RejectedStale, before > Some((*epoch, *version)));
                if is_new {
                    held = Some(order);
                }
            }
            prop_assert_eq!(held.map(|h| (h.epoch, h.version)), arrivals.iter().max().copied());
        }

        #[test]
        fn a_name_finds_its_home(home in 0_usize..200_000) {
            prop_assert_eq!(index_of(&device_id(home)), Some(home));
        }
    }
}
