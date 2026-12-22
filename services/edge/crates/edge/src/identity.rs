//! Keys made by `infra/identity/provision.py`: who may order a home about, and what proves that a home said something.

use std::{error::Error, fs, path::Path};

use contracts::common::{Meta, Signed};
use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use sha2::{Digest, Sha256};
use tonic::transport::{Certificate, ClientTlsConfig, Identity};

/// Signs for every device and meter. Each has its own key, derived from one seed.
pub struct FleetKeys {
    seed: String,
}

impl FleetKeys {
    pub fn new(seed: impl Into<String>) -> Self {
        Self { seed: seed.into() }
    }

    fn key(&self, key_id: &str) -> SigningKey {
        SigningKey::from_bytes(&Sha256::digest(format!("{}|{key_id}", self.seed)).into())
    }

    pub fn sign(&self, key_id: String, device_id: String, meta: Meta, payload: Vec<u8>) -> Signed {
        let signature = self.key(&key_id).sign(&payload).to_bytes().to_vec();
        Signed {
            meta: Some(meta),
            device_id,
            key_id,
            payload,
            signature,
        }
    }
}

/// Whether dispatch, and nobody else, signed exactly these payload bytes.
pub fn is_from_dispatch(order: &Signed, dispatch: &VerifyingKey) -> bool {
    order.key_id == "dispatch"
        && Signature::from_slice(&order.signature).is_ok_and(|s| dispatch.verify_strict(&order.payload, &s).is_ok())
}

pub struct Keys {
    pub fleet: FleetKeys,
    pub dispatch: VerifyingKey,
    pub tls: ClientTlsConfig,
}

impl Keys {
    pub fn load(keys: &Path) -> Result<Self, Box<dyn Error>> {
        let text = |path: &str| fs::read_to_string(keys.join(path)).map_err(|e| format!("{path}: {e}"));
        let public = text("public/keys.csv")?;
        let dispatch = public
            .lines()
            .find_map(|l| l.strip_prefix("dispatch,"))
            .ok_or("no dispatch key in keys.csv")?;
        let mut raw = [0; 32];
        hex::decode_to_slice(dispatch, &mut raw)?;
        Ok(Self {
            fleet: FleetKeys::new(text("edge/fleet.seed")?.trim()),
            dispatch: VerifyingKey::from_bytes(&raw)?,
            tls: ClientTlsConfig::new()
                .domain_name("gateway")
                .ca_certificate(Certificate::from_pem(text("public/ca.crt")?))
                .identity(Identity::from_pem(
                    text("edge/concentrator.crt")?,
                    text("edge/concentrator.key")?,
                )),
        })
    }
}
