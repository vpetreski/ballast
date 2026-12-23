#!/usr/bin/env bash
# What the workflows in .github/ decide and install, here so that it also runs on a laptop.
#   checks/ci.sh plan          which jobs this change needs, as a line for $GITHUB_OUTPUT
#   checks/ci.sh verdict       fails unless every job in $NEEDS did what the plan says
#   checks/ci.sh test          tests the two above
#   checks/ci.sh tool NAME     puts one pinned program into $RUNNER_TEMP/bin
#   checks/ci.sh volume NAME   a Docker volume whose files lie in ~/.cache/ballast, where a cache can save them
#   checks/ci.sh passwords     writes .env for a stack that is thrown away
#   checks/ci.sh fetch DOCKER… a docker command, once more if a server far away refused to deliver, and never for another reason
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Every job of check.yml that may be left out. A service without a line here fails the plan.
readonly SERVICES=(edge gateway pulse dispatch forecast copilot market ledger members control-room)
readonly JOBS=("${SERVICES[@]}" contracts model island platform stack code-scanning)
readonly REFUSED='status code (429|50[234])|too many requests|connection reset by peer|TLS handshake timeout|i/o timeout'
PAUSE=30

needed_for() { # one changed path
  case $1 in # the chart is compared with these files of the services
    services/*/compose.yaml | services/*/Dockerfile | services/control-room/nginx.conf) echo platform ;;
  esac
  case $1 in
    docs/* | reports/* | LICENSE | .gitattributes | .github/dependabot.yml | README.md | */README.md) ;; # read by people and by checks/
    services/edge/* | services/control-room/*) echo "$(cut -d/ -f2 <<<"$1") island stack code-scanning" ;;
    services/*/*) echo "$(cut -d/ -f2 <<<"$1") stack code-scanning" ;;
    spec/*) echo model dispatch ;; # the saga walks the traces of the model
    infra/cloud/* | infra/kubernetes/* | infra/policy/* | .github/workflows/platform.yml) echo platform code-scanning ;;
    infra/observability/*) echo stack code-scanning ;;
    checks/ci.sh) echo "${JOBS[@]}" ;;
    checks/stack.py | checks/traces.py) echo stack code-scanning ;;
    checks/*) echo code-scanning ;;
    *) echo "${JOBS[@]}" ;; # contracts, scenario, conformance, the platform, the workflows, and whatever nobody thought of
  esac
}

plan() {
  local dir path paths job wanted=" "
  for dir in services/*/; do
    dir=$(basename "$dir")
    [[ " ${SERVICES[*]} " == *" $dir "* ]] || { echo "services/$dir has no job in .github/workflows/check.yml" >&2; return 1; }
  done
  if [[ $EVENT == workflow_dispatch && -n ${ONLY:-} ]]; then
    for job in $ONLY; do
      [[ " ${JOBS[*]} " == *" $job "* ]] || { echo "there is no job of that name; there are: ${JOBS[*]}" >&2; return 1; }
    done
    wanted+="$ONLY "
  elif [[ $EVENT != workflow_dispatch && $PRIVATE != false ]]; then
    echo "The repository is private, and minutes cost money: only the cheap job runs, unless somebody starts this by hand." >&2
  elif [[ -n ${BASE:-} ]] && paths=$(git diff --name-only --no-renames "$BASE...HEAD"); then
    while IFS= read -r path; do [[ -z $path ]] || wanted+="$(needed_for "$path" | tr '\n' ' ')"; done <<<"$paths"
  else # started by hand or by the clock, or the branch was rewritten
    wanted+="${JOBS[*]} "
  fi
  [[ $PRIVATE == false ]] || wanted=${wanted//code-scanning/} # GitHub sells it separately for private repositories
  for job in "${JOBS[@]}"; do
    [[ $wanted == *" $job "* ]] && echo "$job true" || echo "$job false"
  done | jq -Rrn '"run=" + ([inputs | split(" ") | {(.[0]): (.[1] == "true")}] | add + {repository: true} | tojson)'
}

verdict() {
  jq -r '
    (.plan.outputs.run // "{}" | fromjson) as $run
    | (keys + ($run | keys) - ["plan"] | unique[]) as $job
    | {true: "success", false: "skipped"}[$run[$job] | tostring] as $must
    | (.[$job].result // "missing") as $is
    | "\(if $is == $must then "ok  " else "FAIL" end)  \($job): \($is)\(if $is == $must then "" else ", planned: \($must // "nothing")" end)"
  ' <<<"$NEEDS" | tee "${RUNNER_TEMP:-/tmp}/verdict"
  [[ $(jq -r .plan.result <<<"$NEEDS") == success ]] || { echo "FAIL  plan"; return 1; }
  ! grep -q ^FAIL "${RUNNER_TEMP:-/tmp}/verdict"
}

expect() { # what, wanted, seen
  [[ $2 == "$3" ]] && echo "ok    $1" || { echo "FAIL  $1: expected '$2', got '$3'"; failed=1; }
}

planned() { plan 2>/dev/null | sed 's/^run=//' | jq -r 'del(.repository) | to_entries | map(select(.value).key) | join(" ")'; }

judged() { # result of the plan, of edge and of market; the plan wanted edge only
  local needs='{plan: {result: $p, outputs: {run: "{\"edge\":true,\"market\":false}"}}, edge: {result: $e}, market: {result: $m}}'
  NEEDS=$(jq -n --arg p "$1" --arg e "$2" --arg m "$3" "$needs") verdict >/dev/null && echo green || echo red
}

self_test() {
  failed=0
  export PRIVATE=false EVENT=pull_request ONLY='' BASE=x
  local changed all="${JOBS[*]}"
  git() { printf '%s\n' "${changed[@]}"; }
  changed=(docs/building.md services/edge/README.md); expect "prose needs no module" "" "$(planned)"
  changed=(services/market/src/Auction.cs); expect "a service needs itself and the stack" "market stack code-scanning" "$(planned)"
  changed=(services/edge/Cargo.lock); expect "the simulator also needs the browser module" "edge island stack code-scanning" "$(planned)"
  changed=(services/copilot/src/copilot/prompt.md); expect "a prompt is code" "copilot stack code-scanning" "$(planned)"
  changed=(infra/cloud/aws/main.tf); expect "the clouds need no module" "platform code-scanning" "$(planned)"
  changed=(services/market/Dockerfile); expect "the chart follows the services" "market platform stack code-scanning" "$(planned)"
  changed=(spec/traces.txt); expect "the traces are tests of dispatch" "dispatch model" "$(planned)"
  for changed in contracts/topics.toml scenario/island.toml conformance/vectors/trip.json compose.yaml something/new; do
    expect "$changed needs everything" "$all" "$(planned)"
  done
  git() { return 128; }; expect "a base that is gone needs everything" "$all" "$(planned)"
  BASE='' EVENT=schedule; expect "the clock needs everything" "$all" "$(planned)"
  PRIVATE=true; expect "a private repository runs only the cheap job" "" "$(planned)"
  PRIVATE=''; expect "so does one that does not say what it is" "" "$(planned)"
  PRIVATE=true EVENT=workflow_dispatch; expect "by hand it runs all but the code scan" "${all/ code-scanning/}" "$(planned)"
  ONLY="edge model"; expect "by hand it runs what was asked for" "edge model" "$(planned)"
  ONLY="edge nonsense"; expect "a job that does not exist is refused" "" "$(planned 2>/dev/null || true)"
  unset -f git
  expect "as planned" green "$(judged success success skipped)"
  expect "a job failed" red "$(judged success failure skipped)"
  expect "a job was cancelled" red "$(judged success cancelled skipped)"
  expect "a job was skipped although it was needed" red "$(judged success skipped skipped)"
  expect "a job ran although it was not planned" red "$(judged success success success)"
  expect "the plan failed" red "$(judged failure skipped skipped)"
  expect "a planned job is not in needs" red "$(NEEDS='{"plan":{"result":"success","outputs":{"run":"{\"edge\":true}"}}}' verdict >/dev/null && echo green || echo red)"
  PAUSE=0
  local calls; calls=$(mktemp)
  docker() { echo x >>"$calls"; [[ $(wc -l <"$calls") -ge $good ]] || { echo "$says"; return "$gives"; }; }
  tried() { good=$1 gives=$2 says=$3; : >"$calls"; fetch docker "$4" >/dev/null 2>&1 && code=0 || code=$?; echo "$code after $(($(wc -l <"$calls")))"; }
  expect "a build that was refused is tried again" "0 after 2" "$(tried 2 1 'Received status code 429 from server' build)"
  expect "an image that did not arrive, too" "0 after 3" "$(tried 3 125 'read: connection reset by peer' run)"
  expect "but not for ever" "125 after 3" "$(tried 9 125 'connection reset by peer' run)"
  expect "a build with a fault fails at once" "1 after 1" "$(tried 2 1 'error: cannot find symbol' build)"
  expect "a test that failed is never repeated" "1 after 1" "$(tried 2 1 'connection reset by peer' run)"
  unset -f docker; rm "$calls"
  return "$failed"
}

tool() { # by hand: the version is in the address, and the hash is the one GitHub shows for that file of the release
  local bin=${RUNNER_TEMP:?}/bin url sum
  case $1 in
    gitleaks) url=gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz sum=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb ;;
    actionlint) url=rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz sum=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 ;;
    zizmor) url=zizmorcore/zizmor/releases/download/v1.33.1/zizmor-x86_64-unknown-linux-gnu.tar.gz sum=3e6a301c7a820a2501915f5a9de8c0486da82bdec7965f068477538a98743d43 ;;
    buf) url=bufbuild/buf/releases/download/v1.76.0/buf-Linux-x86_64.tar.gz sum=438d5cb18211b3109897eeb2b5665c4e34a649613cbec305f3088417a4e07f1d ;;
    cargo-deny) url=EmbarkStudios/cargo-deny/releases/download/0.22.3/cargo-deny-0.22.3-x86_64-unknown-linux-musl.tar.gz sum=f035cdae94653ba549241b4ef9e442b35649e9f7f5c1ee462381571763a9ff8c ;;
    trivy) url=aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz sum=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6 ;;
    *) echo "no such tool: $1" >&2; return 2 ;;
  esac
  mkdir -p "$bin/.$1"
  curl --fail --silent --show-error --location --retry 3 --output "$bin/$1.tar.gz" "https://github.com/$url"
  echo "$sum  $bin/$1.tar.gz" | shasum -a 256 --check --quiet
  tar -xzf "$bin/$1.tar.gz" -C "$bin/.$1"
  install -m 755 "$(find "$bin/.$1" -type f -perm -100 -name "$1")" "$bin/$1"
  [[ -z ${GITHUB_PATH:-} ]] || echo "$bin" >>"$GITHUB_PATH"
}

volume() {
  mkdir -p "$HOME/.cache/ballast/$1"
  docker volume create --opt type=none --opt o=bind --opt device="$HOME/.cache/ballast/$1" "$1"
}

passwords() {
  local name
  for name in POSTGRES PULSE_DB DISPATCH_DB MARKET_DB LEDGER_DB MEMBERS_DB COPILOT_DB; do echo "${name}_PASSWORD=only-for-this-check"; done >.env
}

# Docker answers 125 when a container never began, for instance because its image did not arrive. A build says why it failed.
fetch() {
  local log code try; log=$(mktemp)
  for try in 1 2 3; do
    code=0; "$@" 2>&1 | tee "$log" || code=${PIPESTATUS[0]}
    [[ $code != 0 && $try != 3 ]] || break
    [[ $code == 125 || $2 == build ]] && grep -qiE "$REFUSED" "$log" || break
    echo "A server far away refused to deliver. Again in $((PAUSE * try)) s." >&2; sleep "$((PAUSE * try))"
  done
  rm "$log"; return "$code"
}

case "${1:-}" in
  plan | verdict | passwords) "$1" ;;
  tool | volume) "$1" "${2:?a name}" ;;
  fetch) shift; fetch "$@" ;;
  test) self_test ;;
  *) sed -n '2,10p' "$0" >&2; exit 2 ;;
esac
