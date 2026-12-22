# syntax=docker/dockerfile:1
# Built from the repository root, because the contracts live there.
FROM --platform=$BUILDPLATFORM golang:1.27.5-alpine AS build
WORKDIR /src
COPY contracts/go.mod contracts/
COPY services/gateway/go.mod services/gateway/go.sum services/gateway/
WORKDIR /src/services/gateway
RUN go mod download
COPY contracts/gen/go /src/contracts/gen/go
COPY services/gateway/*.go ./
ARG TARGETOS TARGETARCH
RUN --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -p 4 -trimpath -ldflags='-s -w' -o /gateway .

FROM scratch
COPY --from=build /gateway /gateway
USER 65532:65532
ENTRYPOINT ["/gateway"]
