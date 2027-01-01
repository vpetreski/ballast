# kubernetes

One Helm chart that runs all ten services from one list, and a script that proves it: a real cluster on this machine, the same end-to-end test as
`./ballast test`, and then nothing left.

    infra/kubernetes/kind.sh

Needs Docker with 4 GB to spare, [kind](https://kind.sigs.k8s.io) 0.33, `kubectl` and Python 3.11+. It builds the images, starts one node, installs the chart with 50 homes,
follows one power trip from the battery to the member's statement, tries doors that must be shut, and deletes the cluster, also when something fails.
Exit code 0 means all of it worked. `BALLAST_HOMES`, `BALLAST_PORTS` and `BALLAST_PROJECT` mean what they mean for `./ballast`; `BALLAST_KEEP=1` leaves the cluster for a look.

## Why Kubernetes here, and when not

For this system on one machine, not at all: `./ballast up` is simpler, starts faster and tests the same code. Kubernetes begins to pay when three things are true at once:
several machines, services that must come back without a person, and more than one team or cloud. Ballast has ten services in nine languages that all
want the same six things (probes, limits, a stop with warning, no root, a closed network, a secret), and there one list is worth its price. With three services
and one region I would take the container service of the cloud and have less to look after.

## How it works

[`values.yaml`](chart/values.yaml) has one entry per service. What a service may talk to is said there once, and both sides of every
network policy are made from it:

```yaml
copilot:
  port: 7460
  user: 65532
  memory: 128Mi
  calls: {pulse: 7440}
  uses: [kafka, postgres]
```

| | `mode: production` | `mode: kind` |
|---|---|---|
| Kafka, topics, PostgreSQL | exist already, [made by Terraform](../cloud/README.md) | one small pod each, without a disk, and a job that makes the topics |
| Pods | two of `gateway`, `dispatch`, `control-room` | one of each |
| Devices | a TCP load balancer in front of `gateway` | `edge` calls `gateway` directly |
| Values | [`production.example.yaml`](production.example.yaml) shows what has to be given | [`kind.yaml`](kind.yaml) |

A service that does not exist yet is played by the stand-in: `kind.sh` looks for `services/<name>/Dockerfile`, `./ballast up` for `services/<name>/compose.yaml`. When it is there, the service itself runs.
A new service or a telemetry collector joins by values: an entry in the list, or `telemetry.endpoint` and `outside.telemetry.peers`.

The chart carries no secret. It expects these to exist: `<service>-db` for the six services with a database and `copilot-operator`, each with the key `password`; `keys-dispatch`,
`keys-edge`, `keys-gateway`; and the ConfigMap `keys-public`.

## The hard part

**When not to restart.** `/healthz` answers 503 while Kafka is away. As a liveness probe that would restart every pod in a loop during an outage of Kafka, and each would
lose what it had read. So it decides only whether a pod gets requests. A pod is restarted when its port no longer answers.

**`pulse` cannot be updated by rolling.** One instance is on duty and holds a lock; the next one says 503 until it gets it. A rolling update waits for the new pod to be ready before
it stops the old one, so both would wait for ever. `pulse` and `edge` stop first and start then. For the same reason `pulse` has one pod and no disruption budget: a second one
would never count as ready.

**Kubernetes sets variables nobody asked for.** For a Service named `dispatch` every pod gets `DISPATCH_PORT=tcp://10.…`, and `dispatch` reads a number from a variable of that
name. `enableServiceLinks: false` switches this off.

**An Erlang VM on a node without a limit for open files.** It makes a table with room for as many connections as there may be open files. On the kind node that is a thousand million, and
`pulse` was killed for memory one second after its start, without a line in its log. Compose never shows this. `ERL_ZFLAGS: +Q 65536` in the values cures it.

**Stopping.** Kubernetes sends SIGTERM and takes the pod out of its Service at the same moment, so for a short time others still call it. Every pod waits five seconds before it hears
the signal, and has 25 more to finish.

## What is checked

`infra/policy/check.sh` renders both modes and compares them with the files they follow; `kind.sh` runs one of them.

| Claim | Where |
|---|---|
| Limits, ports, users and variables are those of each `compose.yaml` and Dockerfile | `test_chart.py`, `test_memory_ports_and_users…`, `test_what_a_service_reads…` |
| Every open door is one the code uses, and is open on both sides | `test_the_doors_are_the_calls…`, `test_every_door_is_open…` |
| Doors that are not in the list are shut, also to the internet | `kind.sh`, "doors", on the real network |
| No root, read-only, limits, pinned images, no secrets | [the policies](../policy/README.md); in kind the API server also enforces the `restricted` profile |
| Wrong values are refused with the name of the field | `test_the_schema_refuses` |
| The same names as in the clouds | `test_the_clouds_know_the_same_names` |
| The production manifests are valid | `kind.sh` lets a real API server check them, without creating anything |
| The story works, from a trip to a statement | `kind.sh` with [`skeleton/e2e.py`](../../skeleton/e2e.py) |

**Not checked:** two pods of one service on several nodes, the disruption budgets, a rolling update under load, and anything about a cloud's own load balancer.

## Before a real cluster

- [What has to change in the services](../cloud/README.md#what-has-to-change-in-the-services-first), above all TLS and a login for Kafka.
- `control-room` finds the others through the DNS server of Docker, whose address is in its `nginx.conf`. [`nginx.sh`](nginx.sh) prints that file for a cluster, and stops if it no longer
  finds what it replaces.
- **EKS Auto Mode** ignores network policies until the ConfigMap `amazon-vpc-cni` in `kube-system` says `enable-network-policy-controller: "true"`. It has no DNS pod to name in a policy, so
  `outside.dns` needs the address of the DNS service, as in the example. It also has no storage class until you make one.
- **AKS and GKE** need their own address or name for `outside.identity`: the metadata server on GKE, Entra on AKS, which is a public name that a network policy cannot say.
- Processor requests are a guess of 50 m for each service, not a measurement. There is no processor limit, on purpose: it would slow a service down when it matters.
- `edge` keeps its evidence on one disk in one zone. Real concentrators have their own.
