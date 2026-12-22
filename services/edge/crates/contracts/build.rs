//! Generates the messages and the gateway client and server. Only the packages this service speaks.

fn main() -> std::io::Result<()> {
    const ROOT: &str = "../../../../contracts/proto";
    println!("cargo::rerun-if-changed={ROOT}");
    let used = ["dispatch", "gateway", "sim"].map(|package| match package {
        "sim" => format!("{ROOT}/ballast/sim/v1/clock.proto"),
        other => format!("{ROOT}/ballast/{other}/v1/{other}.proto"),
    });
    tonic_prost_build::configure()
        .build_transport(false) // its helper is called `connect` too, and collides with our rpc
        .include_file("all.rs")
        .compile_protos(&used, &[ROOT.to_owned()])
}
