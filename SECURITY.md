# Security

Please report a weakness [privately on GitHub](https://github.com/vpetreski/ballast/security/advisories/new), not in an issue. Say which commit you used, what you
did and what happened. Only `main` is maintained.

Ballast is a simulation that runs on one computer. The [threat model](docs/threat-model.md) says what it protects and which test shows it. Its
[known gaps](docs/threat-model.md#4-known-gaps) are written down on purpose, for example that Kafka asks nobody who they are. You do not have to report those. A way
around a protection that the threat model does claim is what I would like to hear about.
