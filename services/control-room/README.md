# control-room

The page that shows the whole project: the same power station fails on three copies of one island, and ten thousand lights on
each show who keeps them on. The demo runs the real physics in the browser and needs no server; beside the running system the
same page also follows one real event from the order to the explanation.

## Why TypeScript

The page takes data from seven services in seven languages and must not believe any of them. TypeScript with its strictest settings and a
schema at the border ([`shapes.ts`](src/live/shapes.ts)) make the difference between "checked" and "hoped for" visible in the types: no
component can touch an answer that was not read first. React fits a page in which a few controls change everything else. The
physics is not written here at all: it is the Rust of [`services/edge`](../edge), compiled to WebAssembly.

## How it works

```mermaid
flowchart LR
  subgraph browser
    W[island_wasm<br/>Rust] --> R["three runs<br/>run.ts"]
    P["player<br/>one clock"] --> S
    R --> S["lights, trace, numbers"]
    W2[the same module<br/>in a worker] --> M[map of 2,806 runs]
    L["live part<br/>shapes.ts, stream.ts"]
  end
  N[nginx 7400] --> browser
  L -- "/api/service/v1/..." --> N
  N --> E[edge] & U[pulse] & D[dispatch] & K[market] & G[ledger] & B[members] & C[copilot]
```

| Build | Command              | What it is                                                                                     |
| ----- | -------------------- | ---------------------------------------------------------------------------------------------- |
| demo  | `npm run build:demo` | Static files. No service, no live code in the bundle. [`vercel.json`](vercel.json) deploys it. |
| live  | `npm run build:live` | The same page and the live part. The [`Dockerfile`](Dockerfile) puts it behind nginx.          |

**The lights.** Each stands for a ten-thousandth of the demand, 40 kW. The physics says how much is cut and when; the drawing
decides where. Relays open feeders and not houses, so the lights are divided into 40 neighbourhoods of 250, the largest size of
which every relay stage is a whole number ([`island.ts`](src/stage/island.ts)). Two WebGL calls per island draw them, the glow and
the lamps, and only in frames in which a light is going out. Without WebGL a plain canvas does it.

**The controls.** Every change computes all three islands again, from rest to nine seconds after the trip. The latest
cut that a search over the steps of the controls found comes after 8.2 s. A property test looks for a later one than nine.

**The map.** A worker tries 61 round trips for 46 values of inertia, coarse first. It shows where the cloud is good enough, and the
text next to it says so too: with enough inertia it is. The text does not read the map, whose rows are twice as far apart as the
steps of the slider. It computes the answer for the exact place of the sliders, in at most 13 runs, because lights that go out at one
round trip also go out at every longer one. [`map.test.ts`](tests/unit/map.test.ts) compares it with island C at all 283,101 places.

**The live part.** Each panel asks one service and keeps that service's trouble to itself: away, nothing yet, or an answer it does not
understand. What it said before stays, with a note that it is old. The rest of the page does not notice.

The six steps are about one event. Its order is the award whose period contains the moment it began, not the newest one: the next
period is sold before this one is over. It is paid when the operator's account in the ledger, or the home's statement, has a line with
its id. Standing ready is paid once per period, so it has its own heading. Any home can be asked for by its number.

## The hard part: never show what the physics did not say

A picture like this is easy to fake, and easy to get slightly wrong. Three things keep it honest:

1. **One clock.** Lights, trace and numbers are functions of one number, `player.time` ([`player.ts`](src/stage/player.ts)). Playing, pausing and
   dragging cannot disagree, and going back shows exactly what was there before.
2. **A cut is a step, not a slope.** Between two samples, frequency is a straight line. A relay is either open or not, so
   `momentAt` in [`run.ts`](src/physics/run.ts) counts a cut from the first sample that has it. The page is therefore at most one
   sample, 20 ms, late, and never early.
3. **A hole stays a hole.** When the live stream breaks, or brings no new picture for three seconds, the line breaks too
   ([`stream.ts`](src/live/stream.ts)). The page then stops calling it live and shows the frequency that edge reports. A browser gives
   up on an event stream for good when the server answers with an error, which is what happens while pulse restarts. So the page
   waits and connects again itself.

## Run and test only this module

Needs Node 26. From this directory:

```sh
npm ci
npm run dev                         # the demo, at localhost:5173
npm run check                       # types and linter
npm test                            # units and properties, and the module against conformance/vectors/trip.json
npm run build && npm run budget     # both builds, and what a first visit downloads
npx playwright install chromium webkit && npm run test:browser     # both builds in real browsers, with played services
npm run test:door                   # what each service receives through the real nginx (needs Docker)
npm run island:check                # vendor/island is exactly what services/edge builds (needs Docker)
```

When `scenario/island.toml` changes: `npm run island && node scripts/scenario.ts`. Tests fail until that is done.

| Number                                             | Value                    | Command                          |
| -------------------------------------------------- | ------------------------ | -------------------------------- |
| First visit, compressed, without fonts             | 110 KB of 200 KB allowed | `npm run budget`                 |
| The two fonts                                      | 34 KB                    | `ls -l dist/demo/assets/*.woff2` |
| Distance to the Python reference, cases A, B and C | under 2 mHz, 0.2 MW      | `npm test`                       |

The article about the project is not published yet. [`links.ts`](src/links.ts) holds its address and the switch that shows it.

The typeface is [B612](https://github.com/polarsys/b612), drawn for cockpit displays, under the SIL Open Font License
([`B612-OFL.txt`](public/B612-OFL.txt)).

## What it deliberately does not do

- **Compute physics.** If the picture is wrong, the bug is in `services/edge` or in how a sample is read.
- **Know who you are.** Whether you may approve a proposal is decided by the copilot. The page sends the decision and shows the refusal.
  nginx passes the operator's cookie to the copilot and to no other service.
- **Keep anything.** Reload it and the live line starts empty. History belongs to pulse.
- **Bring the light back.** People reconnect customers step by step, and the model ends before that.
- **Send telemetry.** nginx writes one JSON line per request, except for the successful readings an open page asks for all the
  time. Traces begin at the services.
