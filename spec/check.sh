#!/usr/bin/env bash
# Checks the dispatch protocol with TLC, in a container. Fails unless the real design holds AND each broken one is refuted.
#   spec/check.sh           check every variant and print its state counts
#   spec/check.sh traces    write spec/traces.txt, the paths that the Kotlin saga must be able to walk
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

# By hand, Dependabot does not read scripts.
readonly URL=https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
readonly SHA256=b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7
readonly IMAGE=eclipse-temurin:25.0.5.1_2-jre-noble

mkdir -p .tools
[[ -f .tools/tla2tools.jar ]] || curl -fsSL "$URL" -o .tools/tla2tools.jar
echo "$SHA256  .tools/tla2tools.jar" | shasum -a 256 --check --quiet

tlc() { # everything TLC writes goes to /tmp of a container that is thrown away; the repository is read-only
  docker run --rm --cpus 4 --memory 2g --read-only --tmpfs /tmp:rw,size=1g --user 1000:1000 --volume "$PWD:/spec:ro" --workdir /tmp \
    "$IMAGE" sh -c 'cp /spec/*.tla /spec/*.cfg . && exec java -XX:+UseParallelGC -Xmx1200m -cp /spec/.tools/tla2tools.jar tlc2.TLC -deadlock -noGenerateSpecTE "$@"' tlc "$@"
}

if [[ ${1:-} == traces ]]; then
  # One line per step: name, home, watts, then epoch version asked held may failed of h1, h2 and h3.
  docker run --rm --cpus 1 --memory 1g --read-only --tmpfs /tmp --user 1000:1000 --volume "$PWD:/spec:ro" --workdir /tmp "$IMAGE" sh -c '
    cp /spec/*.tla /spec/*.cfg . && mkdir out
    java -cp /spec/.tools/tla2tools.jar tlc2.TLC -workers 1 -deadlock -seed 7 -simulate file=out/t,num=300 -depth 60 -config Trace.cfg DispatchTrace.tla >log || { cat log >&2; exit 1; }
    for n in $(seq 0 299); do tr -d "\n" <out/t_0_$n | grep -oE "step = <<[^>]*>>"; done' |
    sed -E 's/step = <<|>>|"//g; s/, */,/g' >traces.txt
  echo "$(grep -c '^Init' traces.txt) traces, $(grep -vc '^Init' traces.txt) steps"
  exit
fi

failed=0
check() { # config, what must happen, the text that proves it
  local out
  out=$(tlc -workers 4 -config "$1.cfg" Dispatch.tla 2>&1) || true
  if grep -qF "$3" <<<"$out"; then
    echo "ok    $1: $2 | $(grep -E '^[0-9]+ states generated' <<<"$out" | tail -1) $(grep -oE '^Finished in [^ ]+( [0-9]+s)?' <<<"$out")"
  else
    echo "FAIL  $1: expected that $2"
    tail -40 <<<"$out"
    failed=1
  fi
}
check Safety "the design holds" "No error has been found"
check Liveness "when the period is over, every award is released" "No error has been found"
check Arming "one home may refuse or break, all may be late, one leader may crash, and the award is still armed in the end" "No error has been found"
check NoAnswers "without the answers of the homes, nothing is ever armed" "Temporal property ArmedForGood was violated"
check NoFence "without the fence in the database, the homes together hold more than the ceiling" "Invariant CommitmentBounded is violated"
check NoEpochAnywhere "without any epoch, a home obeys the old leader over the new one" "property NeverOlder is violated"
check NoEpochAtHome "behind the fence, the version alone already protects a home" "No error has been found"
exit "$failed"
