use std::{error::Error, fmt::Write, fs, path::Path};

use ed25519_dalek::SigningKey;
use rcgen::{BasicConstraints, CertificateParams, CertifiedIssuer, DnType, ExtendedKeyUsagePurpose, IsCa, KeyPair};
use sha2::{Digest, Sha256};

/// Lays out the keys of a small fleet the way `infra/identity/provision.py` does.
///
/// # Errors
/// When a file cannot be written.
pub fn provision(keys: &Path, homes: usize) -> Result<(), Box<dyn Error>> {
    for folder in ["public", "dispatch", "edge", "gateway"] {
        fs::create_dir_all(keys.join(folder))?;
    }
    let (dispatch, seed) = ([7; 32], "a seed for tests only");
    let public = |seed: &[u8; 32]| hex::encode(SigningKey::from_bytes(seed).verifying_key().as_bytes());
    let mut rows = format!("dispatch,{}\n", public(&dispatch));
    for id in (1..=homes).flat_map(|n| [format!("device:home-{n:05}"), format!("meter:home-{n:05}")]) {
        writeln!(rows, "{id},{}", public(&Sha256::digest(format!("{seed}|{id}")).into()))?;
    }
    fs::write(keys.join("dispatch/signing.key"), hex::encode(dispatch))?;
    fs::write(keys.join("edge/fleet.seed"), seed)?;
    fs::write(keys.join("public/keys.csv"), rows)?;

    let named = |name: &str| -> Result<CertificateParams, rcgen::Error> {
        let mut params = CertificateParams::new(vec![name.to_owned(), "localhost".to_owned()])?;
        params.distinguished_name.push(DnType::CommonName, name);
        Ok(params)
    };
    let mut authority = named("ballast-local-ca")?;
    authority.is_ca = IsCa::Ca(BasicConstraints::Constrained(0));
    let authority = CertifiedIssuer::self_signed(authority, KeyPair::generate()?)?;
    fs::write(keys.join("public/ca.crt"), authority.pem())?;
    for (file, name, usage) in [
        ("gateway/server", "gateway", ExtendedKeyUsagePurpose::ServerAuth),
        ("edge/concentrator", "concentrator", ExtendedKeyUsagePurpose::ClientAuth),
    ] {
        let (mut params, key) = (named(name)?, KeyPair::generate()?);
        params.extended_key_usages.push(usage);
        fs::write(
            keys.join(format!("{file}.crt")),
            params.signed_by(&key, &authority)?.pem(),
        )?;
        fs::write(keys.join(format!("{file}.key")), key.serialize_pem())?;
    }
    Ok(())
}
