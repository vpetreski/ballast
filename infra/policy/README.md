# policy

Rules that no change to the platform may break, written once in Rego and applied to what Terraform would make and what Helm renders. Every rule has a test that plants
the fault it is there for.

    infra/policy/check.sh

The one command for everything static: Terraform, policies and chart. It needs only Docker. The first run builds an image with the tools; the checks run in it without a
network and without a home directory, so they can neither reach a cloud nor find a credential.

## What is refused

| | [Cloud plans](cloud.rego) | [Manifests](kubernetes.rego) |
|---|---|---|
| Public | databases, Kafka, vaults, control planes and nodes with a public side; rules open to `0.0.0.0/0` | pods that join the network or the files of their node |
| Unencrypted | storage without our own key; Kafka and PostgreSQL that accept plain connections | |
| Too many rights | wildcards in AWS policies, `Owner`, `Contributor`, `roles/editor`, `allUsers` and their like; keys that last | root, extra capabilities, privilege escalation, no seccomp profile, a token for the Kubernetes API |
| Secrets in plain text | passwords that would end in the state; credentials in a provider block | in variables, ConfigMaps, or a Secret in the chart |
| Loose ends | [missing tags](configuration.rego) | writable root filesystem, no memory limit, no requests, images without a version, missing labels |

A missing setting is refused like a wrong one: `publicly_accessible` has to be `false` in the plan, not just absent.

## How the plans get here

`terraform test -json -verbose` prints the whole plan of a run with a mocked provider. [`check.sh`](check.sh) cuts out `resource_changes`, which has the same form as in `terraform show -json`, so the same
rules would judge a real plan. The tests use these plans too: they change one argument and expect exactly one refusal. A made-up plan would soon have a different
shape from the real one.

The planted faults earned their place at once. Two rules had never been able to refuse anything: in Rego `not null` is false, so a container without limits passed, and so did a provider without any
tags. And conftest is content with an empty file, which is why an empty plan is a refusal, and why the script ends by planting two faults in front of the very
commands that judged the real files.

## What it does not do

- **It knows the resource types in its tables.** An unknown type is caught only if one of its arguments has a usual name, such as `kms_key_id`. Whoever adds a new kind of store adds
  its line and its fault.
- **It judges what is written, not what runs.** In a real account the cloud's own policy service has to say the same again, for changes that do not come through here.
- **Wildcards are looked for in rights we give to services.** The policy of the AWS key itself has one: the default statement that leaves the decision to IAM.
