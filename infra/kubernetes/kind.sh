#!/usr/bin/env bash
# The whole system on a real Kubernetes, on this machine: ./kind.sh builds the images, starts a cluster of one node, installs the chart,
# follows one power trip through it with skeleton/e2e.py, and deletes the cluster, whatever happened. Exits 0 only if all of it worked.
# Needs Docker with 4 GB to spare, kind, kubectl and Python 3.11+. BALLAST_KEEP=1 keeps the cluster and says how to delete it.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."

readonly CLUSTER="${BALLAST_PROJECT:-ballast}-kind" PORTS="${BALLAST_PORTS:-74}" HOMES="${BALLAST_HOMES:-50}"
# By hand, Dependabot does not read scripts.
readonly NODE=kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5
readonly HELM=alpine/helm:4.3.3@sha256:7a67b35df96f2ebc295072d4748a82853224c8ea70eed5aaddc107482d0589ba
readonly HERE=infra/kubernetes
WORK="$(mktemp -d)"
export KUBECONFIG="$WORK/kubeconfig" # never the one of the user
forwards=()
started=
helm=

say() { printf '\n== %s\n' "$*"; }

kube() { kubectl --namespace ballast "$@"; }

password() { LC_ALL=C od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }

finish() {
  local status=$? pid
  trap - EXIT INT TERM
  if ((status != 0)) && [[ -s $KUBECONFIG ]]; then
    say "FAILED. What the cluster says:"
    kube get pods --output wide || true
    kube get events --field-selector type=Warning --sort-by .lastTimestamp | tail -15 || true
    kube logs --selector app.kubernetes.io/part-of=ballast --all-containers --prefix --tail 5 --max-log-requests 30 || true
  fi
  for pid in ${forwards[@]+"${forwards[@]}"}; do kill "$pid" 2>/dev/null || true; done
  [[ -z $helm ]] || docker rm --force "$helm" >/dev/null 2>&1 || true
  if [[ -n ${BALLAST_KEEP:-} && -n $started ]]; then
    say "kept: export KUBECONFIG=$KUBECONFIG, and in the end: kind delete cluster --name $CLUSTER"
  else
    [[ -z $started ]] || kind delete cluster --name "$CLUSTER"
    find "$WORK" -delete # it held passwords and keys
  fi
  exit "$status"
}

for tool in docker kind kubectl python3; do
  command -v "$tool" >/dev/null || { echo "kind.sh needs $tool" >&2; exit 1; }
done
if grep -qx "$CLUSTER" <<<"$(kind get clusters 2>/dev/null)"; then
  echo "a cluster named $CLUSTER exists already: kind delete cluster --name $CLUSTER" >&2
  exit 1
fi
trap finish EXIT
trap 'exit 130' INT TERM

say "images"
images=()
build() { # name, then what docker build needs
  local name=$1
  shift
  docker build --quiet --provenance=false --tag "ballast-kind/$name:0" "$@" >/dev/null
  images+=("ballast-kind/$name:0")
  echo "$name"
}
docker build --quiet --provenance=false --tag ballast-kind/standin-base:0 skeleton >/dev/null
build standin --file "$HERE/standin.Dockerfile" --build-arg BASE=ballast-kind/standin-base:0 .
standins=() # a service without a Dockerfile yet is played by the stand-in, as in ./ballast up
for name in control-room edge gateway dispatch pulse forecast copilot market ledger members; do
  if [[ -f services/$name/Dockerfile ]]; then
    build "$name" --file "services/$name/Dockerfile" .
  else
    standins+=(--set "services.$name.image=standin" --set "services.$name.args={$name}")
    echo "$name (stand-in)"
  fi
done

say "cluster"
started=1
kind create cluster --name "$CLUSTER" --image "$NODE" --wait 180s
kind load docker-image --name "$CLUSTER" "${images[@]}"

say "secrets, made now and gone with the cluster"
kubectl create namespace ballast
# The API server itself refuses a pod that does not meet the strictest of the three Kubernetes profiles.
kubectl label namespace ballast pod-security.kubernetes.io/enforce=restricted pod-security.kubernetes.io/enforce-version=v1.37
mkdir "$WORK/keys"
# shellcheck disable=SC2016 # the loop belongs to the shell in the container
docker run --rm --network none --user 0 --tmpfs /keys --env BALLAST_HOMES="$HOMES" --entrypoint sh ballast-kind/standin:0 -c '
  mkdir /keys/public /keys/dispatch /keys/edge /keys/gateway &&
  python /ballast/infra/identity/provision.py >&2 && tar -C /keys -c .' | tar -x -C "$WORK/keys"
kube create configmap keys-public --from-file "$WORK/keys/public"
for name in dispatch edge gateway; do kube create secret generic "keys-$name" --from-file "$WORK/keys/$name"; done
for name in postgres-admin {copilot,dispatch,ledger,market,members,pulse}-db copilot-operator; do
  password >"$WORK/password"
  kube create secret generic "$name" --from-file password="$WORK/password"
done

say "chart"
dns="$(kubectl --namespace kube-system get service kube-dns --output 'jsonpath={.spec.clusterIP}')"
"$HERE/nginx.sh" "$dns" ballast >"$WORK/nginx.conf"
kind get kubeconfig --internal --name "$CLUSTER" >"$WORK/internal"
cp -R "$HERE/chart" "$HERE/kind.yaml" "$HERE/production.example.yaml" scenario/island.toml infra/postgres/10-databases.sh "$WORK/"
helm() { # Files go in through a copy: the container may run in a machine that does not see this folder. macOS adds attributes Linux refuses.
  helm="$(docker create --network kind --env KUBECONFIG=/work/internal --workdir /work "$HELM" "$@" \
    --set-file 'files.island\.toml=island.toml' --set-file 'files.nginx\.conf=nginx.conf')"
  COPYFILE_DISABLE=1 tar --no-xattrs -C "$WORK" -c internal nginx.conf chart kind.yaml production.example.yaml island.toml 10-databases.sh |
    docker cp - "$helm:/work/" >/dev/null
  docker start --attach "$helm"
  docker rm "$helm" >/dev/null
}
helm install ballast chart --namespace ballast --values kind.yaml --set "homes=$HOMES" ${standins[@]+"${standins[@]}"} \
  --set-file 'files.databases\.sh=10-databases.sh' --wait --timeout 8m
kube get pods

say "one power trip"
forward() { # service, last two digits of its port
  kubectl --namespace ballast port-forward "service/$1" "$PORTS$2:74$2" >/dev/null &
  forwards+=($!)
  for _ in {1..50}; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$PORTS$2") 2>/dev/null; then return; fi
    sleep 0.2
  done
  echo "port $PORTS$2 does not open" >&2
  return 1
}
forward control-room 00
forward edge 10
forward copilot 60
forward market 70
forward ledger 80
forward members 90
BALLAST_PORTS="$PORTS" BALLAST_HOMES="$HOMES" python3 -I skeleton/e2e.py

say "through the control room, by the name of the service"
curl --fail --silent --show-error --max-time 10 "http://127.0.0.1:${PORTS}00/api/ledger/v1/books"
echo

say "doors"
# forecast declares Kafka and nothing else. Asked from inside its own pod.
door() { # open|shut, host, port
  local seen
  seen="$(kube exec deployment/forecast -- python -c '
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=3).close()
    print("open")
except TimeoutError:
    print("shut")' "$2" "$3")"
  echo "forecast -> $2:$3 is $seen"
  [[ $seen == "$1" ]]
}
door open kafka 9092
door shut postgres 5432
door shut ledger 7480
door shut 1.1.1.1 443

say "the production manifests: would this API server take them?"
kubectl create namespace dry-run >/dev/null
helm template ballast chart --namespace dry-run --values production.example.yaml >"$WORK/production.yaml"
kubectl --namespace dry-run apply --dry-run=server --filename "$WORK/production.yaml" | awk '{split($1, a, "/"); n[a[1]]++} END {for (k in n) print n[k], k}' | sort -rn

say "passed"
