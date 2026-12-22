# 0001 Many languages, on purpose

**Status:** accepted, December 2026

## Context

Ballast has two purposes. It is a working system, and it shows how one person works in many languages. For the first purpose alone, nine
languages for ten services would be a mistake.

## Decision

Each service is written in a language that is a credible fit for its hardest problem, and its README says why. The languages of the
services are Rust, Go, Elixir, Kotlin, Python, C#, Java, Ruby and TypeScript. Beside them stand Bash, SQL, HCL, Rego and TLA+.

"Credible fit" means that a team which already knew the language could defend the choice. It does not mean that no other language would do.
Most would.

## What a real team would do

Use four: Rust in the homes, one JVM language for gateway, dispatch, ledger, market and pulse, Python for the forecast and the assistant,
TypeScript for everything on a screen. The order in which the others should go:

1. **Java and Kotlin** become one. They already share a runtime, a build tool and most libraries.
2. **C#** joins them. The auction is a small pure function and would survive the move almost line by line.
3. **Ruby** goes next, into whichever language owns the web pages.
4. **Go and Elixir** go last, because the gateway's many small waits and pulse's supervised processes use what those languages are good at.

## What it costs

- Every language brings its own compiler, linter, package manager, base image and stream of security updates.
- The same small things exist many times: reading configuration, telemetry, an outbox, a clean shutdown.
- A rule used by two services exists twice. The hash over a list of deliveries is computed in Kotlin, Java and Python. Shared examples in
  [`conformance/vectors`](../../conformance/vectors) hold the copies together, because no compiler can.
- Nobody can review all of it equally well.

What holds it together is what would hold a large company together: contracts in one place, one way to start, stop and test everything, and
tests that cross the borders.
