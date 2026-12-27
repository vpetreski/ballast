# syntax=docker/dockerfile:1
# Generates the contract code for every language. The only tool you need is Docker:
#   docker build --target out --output type=local,dest=gen contracts
# Rust is not here: the edge crate generates its own code at build time.

# By hand, Dependabot reads only the FROM lines: protoc here, and below its plugins for Go, TypeScript and Elixir.
FROM alpine:3.25 AS protoc
ARG TARGETARCH
ARG VERSION=37.1
RUN apk add --no-cache curl unzip
RUN case "$TARGETARCH" in \
      arm64) arch=aarch_64; sum=9a7af4dd2e1fbfd72d84cf8c98733198d0aae28966871e57dca5e90236cc7462 ;; \
      amd64) arch=x86_64;   sum=46f17ec11a31c78aee697c1e588924b8a3c85d72ffbd10690f6b617a331e4bd8 ;; \
      *) echo "unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /p.zip "https://github.com/protocolbuffers/protobuf/releases/download/v$VERSION/protoc-$VERSION-linux-$arch.zip" \
    && echo "$sum  /p.zip" | sha256sum -c - \
    && unzip -q /p.zip -d /protoc && chmod -R a+rX /protoc

# Languages protoc writes by itself.
FROM debian:trixie-slim AS builtin
COPY --from=protoc /protoc /protoc
COPY proto /proto
RUN mkdir -p /out/java /out/kotlin /out/python /out/ruby /out/csharp \
    && /protoc/bin/protoc -I /proto -I /protoc/include \
         --java_out=/out/java --kotlin_out=/out/kotlin \
         --python_out=/out/python --pyi_out=/out/python \
         --ruby_out=/out/ruby \
         --csharp_out=/out/csharp --csharp_opt=base_namespace=Ballast.Contracts \
         $(find /proto -name '*.proto' | sort)

FROM golang:1.27.5-alpine AS go
RUN go install google.golang.org/protobuf/cmd/protoc-gen-go@v1.36.12 \
    && go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@v1.6.2
FROM debian:trixie-slim AS go-out
COPY --from=protoc /protoc /protoc
COPY --from=go /go/bin /usr/local/bin
COPY proto /proto
RUN mkdir -p /out/go && /protoc/bin/protoc -I /proto -I /protoc/include \
      --go_out=/out/go --go_opt=module=github.com/vpetreski/ballast/contracts/gen/go \
      --go-grpc_out=/out/go --go-grpc_opt=module=github.com/vpetreski/ballast/contracts/gen/go \
      $(find /proto -name '*.proto' | sort)

FROM node:26.15.1-trixie-slim AS ts-out
RUN npm install --global --no-audit --no-fund @bufbuild/protoc-gen-es@2.17.0
COPY --from=protoc /protoc /protoc
COPY proto /proto
RUN mkdir -p /out/ts && /protoc/bin/protoc -I /proto -I /protoc/include \
      --es_out=/out/ts --es_opt=target=ts,import_extension=js \
      $(find /proto -name '*.proto' | sort)

FROM elixir:1.20.5-otp-29-slim AS elixir-out
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
RUN mix local.hex --force && mix escript.install hex protobuf 0.17.1 --force
COPY --from=protoc /protoc /protoc
COPY proto /proto
RUN mkdir -p /out/elixir && PATH="$PATH:/root/.mix/escripts" /protoc/bin/protoc -I /proto -I /protoc/include \
      --elixir_out=/out/elixir \
      $(find /proto -name '*.proto' | sort)

FROM scratch AS out
COPY --from=builtin /out /
COPY --from=go-out /out /
COPY --from=ts-out /out /
COPY --from=elixir-out /out /
