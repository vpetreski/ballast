# cloud

**Never applied.** No account, no credential and no call to a cloud API was used, here or in the tests. What this directory holds is checked with
mocked providers and policies, which proves less than it looks: [what the mocks cannot prove](#what-the-mocks-prove-and-what-they-cannot).

How Ballast would run in production on AWS, Azure or Google Cloud: one small Terraform configuration for each, written the way that cloud wants it
instead of behind one common abstraction. Each has a private network, a Kubernetes cluster, Kafka, PostgreSQL, one identity per service, secrets, a key and
a budget alert. The services themselves are installed by the [chart](../kubernetes/README.md).

```mermaid
flowchart TB
  homes[Homes: devices, meters,<br/>concentrators] -- "mutual TLS, ends in gateway" --> lb
  people[Operator, members] --> front[Ingress and sign-in<br/><i>not part of this</i>]
  subgraph region[One region]
    lb[TCP load balancer]
    subgraph zones[Private network over three zones]
      subgraph k8s[Kubernetes, no public endpoint, no public node]
        two[Two pods each, in different zones if there is room:<br/>gateway · dispatch · control-room]
        one[One pod each, started again elsewhere:<br/>pulse · forecast · market · ledger · members · copilot]
      end
      kafka[(Managed Kafka<br/>three copies, three zones)]
      pg[(PostgreSQL<br/>primary in one zone, standby in another)]
    end
    keys[Key management, secrets]
  end
  lb --> two
  front --> two
  two & one -- "TLS, own identity" --> kafka
  two & one -- "TLS, own database" --> pg
  one & two -. "own secret only" .-> keys
  kafka -. "later: copies of the topics" .-> second[Second region]
  pg -. "later: a replica" .-> second
```

`edge` simulates the homes. It is in the chart so that the system has somebody to talk to; with real homes it goes.

## What differs, and what that means here

| | AWS | Azure | Google Cloud |
|---|---|---|---|
| Kubernetes | EKS Auto Mode: AWS runs the nodes | AKS: we choose the nodes, three to six | GKE Autopilot: there are no nodes to choose, pods are billed |
| Kafka | MSK Express: Kafka itself | Event Hubs Premium: **not Kafka**, it speaks its protocol | Managed Service for Apache Kafka: Kafka itself |
| Who may read a topic | IAM, by topic | roles, by event hub | Kafka ACLs, by topic; a topic without one is open to every client, so each gets one |
| PostgreSQL 18 | RDS, standby in another zone | Flexible Server, the same | Cloud SQL Enterprise, the same |
| Identity of a pod | EKS Pod Identity | Entra trusts the cluster's tokens | Workload Identity Federation, linked to a service account |
| Our own key | one KMS key; a service may use it only for its own secret | one Key Vault key; the data services open it as one identity | one Cloud KMS key; Google's service agents open it |
| Devices with client certificates | Network Load Balancer | Standard Load Balancer | passthrough Network Load Balancer |
| What drives the cost | brokers by the hour, NAT and traffic between zones | the Event Hubs processing unit, whether used or not; the nodes | requested memory and processor of the pods; Kafka by vCPU |

- **Event Hubs is where Kafka compatibility ends.** The Standard tier has ten topics, seven days and neither transactions nor compression. Ballast has
  fifteen topics, keeps nine of them for longer and uses both, hence Premium. Even there 90 days is the ceiling, which is exactly what the longest topics need,
  compression is gzip only, which is what [the contract](../../contracts/topics.toml) already asks for, and transactions, with which `forecast` publishes all
  districts or none, were in public preview when this was written. If that is not acceptable, run Kafka on AKS or buy it from a third party.
- **Certificates end in `gateway` on every cloud.** It is the one that will have to know which homes a concentrator may speak for, so nothing in front of it may open the connection: a
  plain TCP load balancer, and none that ends mutual TLS itself.
- **The smallest managed Kafka is large.** Three brokers on AWS, three vCPU on Google Cloud, one processing unit on Azure: they are paid for whether fifty homes send
  something or none does.

## What has to change in the services first

The clouds refuse what the services do today. That is the most useful thing this exercise found.

| Service | Today | Needed |
|---|---|---|
| all but `control-room` | plain Kafka without a login | TLS and OAUTHBEARER (Azure, Google Cloud) or MSK's IAM login (AWS) with the pod's identity |
| `pulse` | plain PostgreSQL connection | TLS: all three slices refuse anything else |
| `members` | looks for PostgreSQL under the fixed name `postgres` | the host from the environment, like the others |
| `dispatch`, `ledger`, `market`, `copilot`, `members` | can use TLS, do not check who answers | `verify-full` with the cloud's certificate authority |
| all | read a password from a Kubernetes Secret | something that copies it there: External Secrets or the Secrets Store driver. AKS and GKE have theirs switched on here, EKS needs one installed |
| `gateway` | one client certificate for all concentrators | one for each, compared with the homes it names |
| `gateway`, `dispatch` | read all public keys from one file | with 10,000 homes the file passes the 1 MiB that a ConfigMap may hold |

### A database per service

One server, one database and one owner per service, one password per owner in a secret that only this service can read. Terraform makes the server and
the secrets, not the databases: the AWS provider has no such resource, and Cloud SQL puts every user made through its API into one powerful role, which would
undo the separation. So a person or a job inside the network runs [`10-databases.sh`](../postgres/10-databases.sh) once, as the admin whose secret the output
`postgres_admin_secret` names. The script was written for a superuser. A managed admin is none, and PostgreSQL then wants one more line before `create database`:

```sql
grant :"name" to current_user with set true;
```

Tried on PostgreSQL 18 with an admin that has only `createdb` and `createrole`: without the line `must be able to SET ROLE`, with it the database is made, and
another service is refused with `permission denied for database`.

## What the mocks prove, and what they cannot

`terraform test` runs the real provider binaries with their real schemas, but every answer of the cloud is invented.

| Proved | Not proved |
|---|---|
| Every argument exists in the pinned provider and has the right type | that the cloud accepts this combination of values, in this region, today |
| The plan is private, encrypted with our key, and has one identity per service that reaches one database secret | that the rights are *enough*: a missing permission shows only when it is used |
| Bad input is refused before anything is planned | quotas, names that are taken, prices |
| All topics of the contract are there with their retention | the order of creation, and how long it takes |

Three places where I expect the first attempt to stop:

1. **Azure, first run.** Key Vault has no public side, so whoever writes the key and the secrets must already be inside a network that this configuration
   is about to make. It needs two steps, or a runner in a network that is joined to it.
2. **Azure, key for the cluster's secrets.** Microsoft's page and the provider's page disagree on whether this provider supports the arrangement that AKS 1.37
   wants (a key without a version). I followed the provider's schema.
3. **Google Cloud, first run.** Google's service agents must exist before they can be given the key, and a new project has none. The command is in
   [`account.tf`](gcp/account.tf).

A plan does not show the tags that the AWS and Google providers add to everything, so [a policy](../policy/configuration.rego) reads them from `versions.tf`.

## Check it

From the root of the repository, with only Docker:

    infra/policy/check.sh

It runs everything on this page in a container without a network and without a home directory. [`ci-example.yml`](ci-example.yml) does the same on GitHub.
After a change of `contracts/topics.toml`, `python3 infra/cloud/topics.py --write` renews [`topics.json`](topics.json), which says who may write and read what on all three.

| Claim | Test |
|---|---|
| Private stores, own key, standby, no public node | `plan` in [aws](aws/tests/aws.tftest.hcl), [azure](azure/tests/azure.tftest.hcl), [gcp](gcp/tests/gcp.tftest.hcl) |
| One identity per service, one reader per secret, only `dispatch` may write orders, no password in the plan | `identities` in the same files |
| Topics as in the contract, within the limits of the product | `topics` |
| Nonsense is refused | `refuses_bad_values` |

## A second region

Not here, because it is a decision about the business and not another variable. What it would take:

- **Homes need nothing.** They act alone in the seconds that count; a region that is away costs new orders and later settlement, not the frequency.
- **One region leads.** `dispatch`, `pulse` and `ledger` allow one writer, held by a lock or lease in PostgreSQL. The second region has a replica of the database and
  copies of the topics, and its services wait.
- **The change of region is an act.** Promote the replica, start the services, move the name that the concentrators call. A replica that lags may have lost the last
  lease, so the epoch has to be raised by hand, or homes would hear two leaders.
- **Offsets do not travel well.** Every reader here can start again from the beginning without counting anything twice. That was built for crashes and is
  what would make this step possible at all.

## What it deliberately does not do

- **No common module for three clouds.** It would hide exactly the differences this directory is there to show.
- **No remote state, no environments, no landing zone.** They belong to the organisation that would run it.
- **No ingress and no sign-in for people.** `control-room` has no login of its own except for decisions; put it behind one before it leaves the network.
- **No image registry.** The chart takes any.
