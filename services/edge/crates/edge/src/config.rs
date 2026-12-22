use std::{env, error::Error, fs, path::PathBuf};

use island_core::Scenario;

pub struct Config {
    pub homes: usize,
    pub brokers: String,
    pub gateway: String,
    pub http: String,
    pub keys: PathBuf,
    pub data: PathBuf,
    pub scenario: Scenario,
}

impl Config {
    pub fn from_env() -> Result<Self, Box<dyn Error>> {
        let or = |name: &str, usual: &str| env::var(name).unwrap_or_else(|_| usual.to_owned());
        let homes = or("BALLAST_HOMES", "50").parse()?;
        if homes == 0 {
            return Err("BALLAST_HOMES must be at least 1".into());
        }
        Ok(Self {
            homes,
            brokers: or("KAFKA_BROKERS", "kafka:9092"),
            gateway: or("GATEWAY_ADDR", "gateway:7421"),
            http: or("EDGE_HTTP", "0.0.0.0:7410"),
            keys: or("BALLAST_KEYS", "/keys").into(),
            data: or("BALLAST_DATA", "/data").into(),
            scenario: toml::from_str(&fs::read_to_string(or("BALLAST_SCENARIO", "/scenario/island.toml"))?)?,
        })
    }
}
