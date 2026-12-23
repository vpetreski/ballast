<div align="center">

# Ballast

**A power station fails. Ten thousand home batteries have one second to save the grid.**

[Watch it happen](https://ballast-grid.vercel.app) · [Read the article, with a film](https://vanja.io/ballast/) · [How it is designed](docs/system-design.md) · [Run it](#run-it) · [Pick your language](#pick-your-language)

[![Three islands after the same failure: two have lost a fifth of their lights, the one in the middle none](docs/images/three-islands.png)](https://ballast-grid.vercel.app)

</div>

Ballast is a virtual power plant for a fictional island. It is a **simulation**: no real homes, no real grid, no real money. Around the simulation stands
a complete system of ten services in nine languages, which arms the batteries, watches the grid, checks who helped, pays them and explains what happened.

It is also a claim that you can test: **the clock picks the architecture.** Whoever has to act within a second must not have to ask anybody.

| The same failure, three times | Lowest frequency | Customers cut off |
|---|---:|---:|
| **A** Conventional power plants only | 48.535 Hz | 20 % |
| **B** and batteries that act by themselves | 49.195 Hz | none |
| **C** and the same batteries, asked by the cloud first | 48.535 Hz | 20 % |

The cloud is not always too slow. If it answers within 0.6 seconds, C saves everybody too. [Try it yourself](https://ballast-grid.vercel.app): the demo runs the
same physics in your browser, and the map below the islands shows where the claim ends.

## Run it

You need Docker with 4 GB of memory and Python. No account, no key, no cloud. The first start builds everything: allow it ten minutes. After that it takes seconds.

```sh
git clone https://github.com/vpetreski/ballast && cd ballast
./ballast up       # builds and starts everything
./ballast test     # trips the power station and follows one home to its payment
```

Then open [localhost:7400](http://localhost:7400) and fail the power station yourself. `./ballast down` removes everything. `./ballast up --observe` adds traces, metrics and
dashboards.

## Pick your language

Each service is small, has one hard problem, and can be read, run and tested alone.

| Language | Service | What it does | The hard problem in it |
|---|---|---|---|
| **Rust** | [edge](services/edge) | simulates the island and the homes | a world that can be killed at any moment and still tells the whole story once |
| **Go** | [gateway](services/gateway) | connects the homes | one stream that must never wait and must never lose |
| **Kotlin** | [dispatch](services/dispatch) | gives the orders, judges the results | a leader that does not know it was replaced |
| **Elixir** | [pulse](services/pulse) | shows the grid live, notices the event | one event, one name, whatever arrives late, twice or never |
| **Python** | [forecast](services/forecast) | says how much can be promised | homes fail together |
| **C#** | [market](services/market) | sells the promise in an auction | deciding once, with the right forecast |
| **Java** | [ledger](services/ledger) | pays, in double-entry books | corrections after the money has moved |
| **Ruby** | [members](services/members) | shows a family its statement | every amount with its calculation |
| **Python + Claude** | [copilot](services/copilot) | explains the event, may propose a change | a wrong sentence with the right numbers |
| **TypeScript** | [control-room](services/control-room) | shows all of it on one page | never show what the physics did not say |

And around them: **TLA+** checks the [protocol for orders](spec), **SQL** guards the [books](services/ledger/src/main/resources/db/migration/V1__books.sql), **HCL** describes the
[clouds](infra/cloud), **Rego** the [rules for them](infra/policy), and **Bash** starts [everything](ballast).

Nine languages for ten services is a showcase and not a recommendation. [Decision 0001](docs/adr/0001-many-languages.md) says what it costs and which four a real team would keep.

## How it works together

```mermaid
flowchart LR
  F["forecast<br/>how much is there?"] --> M["market<br/>sell it"] --> D["dispatch<br/>one order per home"]
  D -- "signed order,<br/>hours before" --> H(["ten thousand homes<br/><b>act alone</b>"])
  H -- "live, may be lost" --> P["pulse<br/>what is happening?"]
  H -- "signed evidence,<br/>never lost" --> D
  P -- "the event" --> D
  D -- "who delivered" --> L["ledger<br/>pay once"] --> B["members<br/>statement"]
  D --> C["copilot<br/>explain"]
  style H stroke-width:4px
```

1. **Hours before**, the forecast says what is there nine times in ten. The market sells it. Every home gets a signed order, checks it and keeps it on its own disk.
2. **The unit fails.** Every home feels the frequency fall in its own socket and follows its order. No arrow in the picture is needed for that.
3. **Afterwards** each home hands in signed evidence, an independent meter agrees or does not, the ledger pays, and the copilot explains it in sentences that a program has proved.

## Go deeper

| If you care about | Start here |
|---|---|
| The whole story | [What Not to Send to the Cloud](https://vanja.io/ballast/), the article, with a documentary film |
| Architecture | [System design](docs/system-design.md): placement by time, ownership, failures, what breaks first at a million homes |
| Decisions | [Ten decisions](docs/adr/README.md), each with what it costs |
| Failure | [Eight ways to break it](failures) on the running system with `./ballast break`, and what must still be true |
| Security | [Threat model](docs/threat-model.md): what stops whom, what was tried, what is open |
| Operations | [Runbooks](docs/runbooks/README.md), [dashboards and alerts](infra/observability) |
| Cloud | [Terraform for AWS, Azure and Google Cloud](infra/cloud), tested and **never applied**; a [Helm chart](infra/kubernetes) tested in a local cluster |
| AI | [An assistant that cannot invent](services/copilot#the-hard-part-a-wrong-sentence-with-the-right-numbers), with an [evaluation](services/copilot#evaluation) and an MCP server |
| Data science | [The forecast](services/forecast#the-hard-part-homes-fail-together) and its [model card](services/forecast/MODEL_CARD.md) |
| Formal methods | [The model of the protocol](spec/Dispatch.tla), with three broken versions that must fail |
| Product | [Who it is for, what was left out](docs/product.md), with a red row in the table |
| Ideas in the code | [An index](docs/arsenal.md), each with its code, its test, and when to leave it out |
| A real mistake | [Postmortem](docs/postmortem.md): every service was green, and nothing worked |
| The sources | [Where the borrowed numbers come from](docs/sources.md), and what not to conclude |

## What is real here and what is not

- **Simulated:** the island, the homes, the meters, the money, the other sellers in the auction, and the year the forecast learned from.
- **Real:** the services, the messages, the databases, the signatures, the crashes in the tests, and every number on this page. [`checks/claims.py`](checks/claims.py) compares each with
  the report it comes from.
- **Never done:** the Terraform was never applied to an account. The copilot never spoke to the real API of Claude; its default writer needs no model.

## How it was made

I set the goal, the limits and the standard. Claude Code wrote the code and the documents inside my own harness: one session that owned the contracts and every merge, and
agents that built the services side by side, each in its own worktree, against a skeleton that ran from the first hour. Independent reviewers then looked for faults. The commits carry their
co-author. What went wrong on the way is in the [postmortem](docs/postmortem.md).

[MIT License](LICENSE) · Vanja Petreski · [vanja.io](https://vanja.io)
