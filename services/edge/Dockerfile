# syntax=docker/dockerfile:1
# Built from the repository root, because the contracts and the scenario live there:
#   docker build -f services/edge/Dockerfile .                                                   the service
#   docker build -f services/edge/Dockerfile --target wasm --output services/edge/pkg .          the browser module
#   docker build -f services/edge/Dockerfile --target native --output DIRECTORY .                the module's answers, without a browser
FROM rust:1.100.1-slim-trixie AS source
RUN apt-get update \
    && apt-get install -y --no-install-recommends cmake g++ libprotobuf-dev make protobuf-compiler \
    && rm -rf /var/lib/apt/lists/*
ENV CARGO_TARGET_DIR=/target CARGO_BUILD_JOBS=4
WORKDIR /ballast/services/edge
COPY contracts/proto /ballast/contracts/proto
COPY scenario /ballast/scenario
COPY conformance/vectors /ballast/conformance/vectors
COPY services/edge .

FROM source AS build
ARG TARGETARCH
# Cargo trusts the time of a file, and the cache may hold a newer build of other sources. Touched files are compiled again.
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    --mount=type=cache,target=/target,id=ballast-edge-$TARGETARCH \
    find crates -name '*.rs' -exec touch {} + && cargo build --locked --release -p edge && cp /target/release/edge /edge && strip /edge && mkdir /data

FROM source AS wasm-build
RUN apt-get update && apt-get install -y --no-install-recommends binaryen nodejs && rm -rf /var/lib/apt/lists/* \
    && rustup target add wasm32-unknown-unknown && cargo install --locked wasm-bindgen-cli@0.2.130
RUN --mount=type=cache,target=/usr/local/cargo/registry ./wasm.sh /pkg

FROM scratch AS wasm
COPY --from=wasm-build /pkg /

FROM source AS native-run
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    cargo run --locked --release -p island-wasm --example native > /native.json

FROM scratch AS native
COPY --from=native-run /native.json /

FROM debian:trixie-slim
COPY --from=build /edge /usr/local/bin/edge
COPY --from=build --chown=65532:65532 /data /data
USER 65532:65532
ENTRYPOINT ["edge"]
