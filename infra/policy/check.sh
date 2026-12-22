#!/usr/bin/env bash
# Every check of infra/cloud, infra/kubernetes and infra/policy that needs no cluster and no cloud: infra/policy/check.sh
# Needs only Docker. The first run downloads the tools into an image; the checks run in it without a network and without a home, so
# they can neither reach a cloud nor find a credential.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

if [[ ${1:-} != inside ]]; then
  docker build --quiet --tag ballast-cloud-checks --file infra/policy/Dockerfile infra >/dev/null
  exec docker run --rm --network none --env HOME=/nowhere --volume "$PWD:/ballast:ro" --workdir /ballast \
    ballast-cloud-checks infra/policy/check.sh inside
fi

say() { printf '\n== %s\n' "$*"; }

say "topics: the clouds make those of contracts/topics.toml"
python3 -I infra/cloud/topics.py

cp -R infra/cloud /tmp/cloud # Terraform writes beside its files, and the repository is read-only
terraform -chdir=/tmp/cloud fmt -check -recursive
for cloud in aws azure gcp; do
  say "$cloud: configuration and tests, with a mocked provider"
  dir=/tmp/cloud/$cloud
  terraform -chdir="$dir" init -backend=false -lockfile=readonly >/dev/null
  terraform -chdir="$dir" validate -no-color
  if ! terraform -chdir="$dir" test -json -verbose >"/tmp/$cloud.log"; then
    jq -r 'select(.type == "diagnostic").diagnostic | "\(.summary): \(.detail) (\(.range.filename):\(.range.start.line))"' "/tmp/$cloud.log"
    exit 1
  fi
  jq -r 'select(.type == "test_run" and .test_run.progress == "complete").test_run | "\(.status) \(.run)"' "/tmp/$cloud.log"
  # The plan of the first run, in the form "terraform show -json" has: what the policies read.
  jq -e 'select(.type == "test_plan" and ."@testrun" == "plan").test_plan | {resource_changes}' "/tmp/$cloud.log" >"/tmp/$cloud.json"
done
jq -n '{plans: ([inputs | {(input_filename | ltrimstr("/tmp/") | rtrimstr(".json")): .}] | add)}' /tmp/{aws,azure,gcp}.json >/tmp/plans.json

say "policies: every rule refuses its planted fault"
opa fmt --fail --list infra/policy
opa check --strict infra/policy
opa test --timeout 60s infra/policy /tmp/plans.json

judge() { conftest test --no-color --policy infra/policy --namespace "$@"; }

say "policies: the three plans"
judge cloud /tmp/{aws,azure,gcp}.json
judge configuration --parser hcl2 infra/cloud/{aws,azure,gcp}/versions.tf

say "chart"
infra/kubernetes/nginx.sh 10.96.0.10 ballast >/tmp/nginx.conf
chart=(infra/kubernetes/chart --namespace ballast --set-file 'files.island\.toml=scenario/island.toml' --set-file 'files.nginx\.conf=/tmp/nginx.conf')
kind=(--values infra/kubernetes/kind.yaml --set-file 'files.databases\.sh=infra/postgres/10-databases.sh')
production=(--values infra/kubernetes/production.example.yaml)
helm lint --strict --quiet "${chart[@]}" "${kind[@]}"
helm lint --strict --quiet "${chart[@]}" "${production[@]}"
helm template ballast "${chart[@]}" "${kind[@]}" >/tmp/kind.yaml
helm template ballast "${chart[@]}" "${production[@]}" >/tmp/production.yaml
python3 -I infra/kubernetes/test_chart.py /tmp/kind.yaml /tmp/production.yaml /tmp/plans.json "${chart[@]}" "${production[@]}"
judge kubernetes /tmp/kind.yaml /tmp/production.yaml

# conftest is content with an empty file or a misspelt namespace. So the same two commands must also refuse something.
say "the gate itself: one fault in a plan, one in a manifest"
jq '(.resource_changes[] | select(.address == "aws_db_instance.main").change.after.publicly_accessible) = true' /tmp/aws.json >/tmp/fault.json
sed 's/readOnlyRootFilesystem: true/readOnlyRootFilesystem: false/' /tmp/production.yaml >/tmp/fault.yaml
for fault in "cloud /tmp/fault.json" "kubernetes /tmp/fault.yaml"; do
  read -r namespace file <<<"$fault"
  if judge "$namespace" "$file" >/tmp/said; then
    echo "$file was not refused" >&2
    exit 1
  fi
  grep -m 1 FAIL /tmp/said
done

say "passed"
