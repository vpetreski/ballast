# syntax=docker/dockerfile:1
# Built from the repository root: docker build -f services/pulse/Dockerfile .
FROM elixir:1.20.5-otp-29-slim AS build
# brod checks its messages with a small C library (crc32c), hence the compiler.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates cmake g++ make && rm -rf /var/lib/apt/lists/*
RUN mix local.hex --force && mix local.rebar --force
ENV MIX_ENV=prod ELIXIR_ERL_OPTIONS="+S 4:4"
WORKDIR /ballast/services/pulse
COPY services/pulse/mix.exs services/pulse/mix.lock ./
RUN mix deps.get --only prod
COPY services/pulse/config/config.exs config/
RUN mix deps.compile
COPY contracts/gen/elixir /ballast/contracts/gen/elixir
COPY services/pulse/priv priv
COPY services/pulse/lib lib
COPY services/pulse/config/runtime.exs config/
RUN mix release --path /app

FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libncurses6 libsctp1 libssl3t64 libstdc++6 && rm -rf /var/lib/apt/lists/*
COPY --from=build /app /app
# No node name: nobody connects to this machine from outside. Files the release writes at start go to /tmp.
ENV LANG=C.UTF-8 RELEASE_DISTRIBUTION=none RELEASE_TMP=/tmp
USER 10001
EXPOSE 7440
# Schedulers that find nothing to do go to sleep at once instead of burning the processor time of the container.
# Erlang makes its port table as large as the limit for open files. Where there is none, that takes over a gigabyte: hence +Q.
ENV ERL_FLAGS="+S 4:4 +sbwt none +sbwtdcpu none +sbwtdio none +Q 65536"
ENTRYPOINT ["/app/bin/pulse", "start"]
