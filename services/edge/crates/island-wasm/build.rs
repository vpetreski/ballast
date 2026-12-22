//! Bakes `scenario/island.toml` into the module as a constant, so the page ships no parser and no second copy of a value.

use std::{env, error::Error, fs, path::Path};

const SCENARIO: &str = "../../../../scenario/island.toml";

fn main() -> Result<(), Box<dyn Error>> {
    println!("cargo::rerun-if-changed={SCENARIO}");
    let scenario: island_core::Scenario = toml::from_str(&fs::read_to_string(SCENARIO)?)?;
    // The debug form of plain structs of numbers and arrays is also the Rust expression that builds them.
    fs::write(
        Path::new(&env::var("OUT_DIR")?).join("scenario.rs"),
        format!("{scenario:?}"),
    )?;
    Ok(())
}
