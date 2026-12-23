# syntax=docker/dockerfile:1
# Built from the repository root: docker build -f services/control-room/Dockerfile .
FROM --platform=$BUILDPLATFORM node:26.15.1-trixie-slim AS build
WORKDIR /control-room
COPY services/control-room/package.json services/control-room/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY services/control-room .
RUN npm run build:live

FROM nginx:1.30.9-alpine3.24@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
# The image is the newest there is; some packages in it already have security updates.
RUN apk --no-cache upgrade
COPY services/control-room/nginx.conf /etc/nginx/nginx.conf
COPY --from=build /control-room/dist/live /srv
USER nginx
EXPOSE 7400
# Quit lets a request finish; an open event stream is cut after a moment by Docker.
STOPSIGNAL SIGQUIT
ENTRYPOINT ["nginx", "-g", "daemon off;"]
