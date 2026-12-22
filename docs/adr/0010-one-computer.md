# 0010 One computer, no cloud account

**Status:** accepted, December 2026

## Context

A repository that needs a cloud account is read and not run. One that runs only on its author's computer proves nothing either. And cloud skills are part of
what this project wants to show.

## Decision

- `./ballast up` starts everything on one computer with Docker. No account, no key, no cost. Every container has a memory limit.
- The public demo is static files. The physics runs in the visitor's browser, so there is no server to pay for or to break into.
- Kubernetes manifests are tested on a cluster inside Docker.
- For AWS, Azure and Google Cloud there is one small Terraform slice each: a cluster, Kafka, PostgreSQL and identities. They are validated,
  tested with mocked providers and checked by policies. **They were never applied.** No account was used, and no claim is made that they would work at
  the first attempt.

## What else was possible

**Deploy it for real.** It costs money every month, and a public system with ten services has to be watched by somebody.

**Leave the cloud out.** Honest and simple, but then a reader learns nothing about how the parts would be placed there.

**Argo CD, a service mesh, a full landing zone.** Each solves a problem of many teams or many clusters. Here they would be decoration.

## What it costs

- Nobody has seen this system under a real network, a real disk failure or real load. Numbers in this repository were measured on a laptop and say so.
- One broker, one database server and one host: the local system survives the death of a process, and not of the computer.
- Terraform that was never applied is a draft, however well it is tested.
