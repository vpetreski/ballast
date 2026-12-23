"""What the rendered chart must be, compared with the files it follows: compose.yaml, the Dockerfiles, nginx.conf, the cloud plans.

Called by infra/policy/check.sh: test_chart.py KIND.yaml PRODUCTION.yaml PLANS.json HELM_ARGUMENTS...
"""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
NAME = "app.kubernetes.io/name"
KIND, PRODUCTION = ([d for d in yaml.safe_load_all(Path(p).read_text()) if d] for p in sys.argv[1:3])
PLANS = json.loads(Path(sys.argv[3]).read_text())["plans"]
HELM = sys.argv[4:]
SERVICES = yaml.safe_load((ROOT / "infra/kubernetes/chart/values.yaml").read_text())["services"]


def of(docs: list, kind: str) -> dict:
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == kind}


def pod(deployment: dict) -> dict:
    return deployment["spec"]["template"]["spec"]


def env(container: dict) -> dict:
    return {e["name"]: e.get("value") for e in container["env"] or []}


def names(peers: list) -> set:
    """The pods a list of peers means. Somebody outside the namespace is written as it stands."""
    found = set()
    for peer in peers:
        selector = {} if "namespaceSelector" in peer else peer.get("podSelector", {})
        found |= {selector["matchLabels"][NAME]} if "matchLabels" in selector else set()
        found |= {n for e in selector.get("matchExpressions", []) for n in e["values"]}
        if not selector:
            found.add(json.dumps(peer, sort_keys=True))
    return found


def doors(docs: list, direction: str) -> set:
    """(from, to, port) as the policies of one side say it."""
    side = {"egress": "to", "ingress": "from"}[direction]
    return {
        (me, other, port["port"]) if direction == "egress" else (other, me, port["port"])
        for me, policy in of(docs, "NetworkPolicy").items()
        for rule in policy["spec"].get(direction) or []
        for other in names(rule[side])
        for port in rule["ports"]
    }


class Chart(unittest.TestCase):
    def test_every_service_is_there_in_both_modes(self):
        self.assertEqual(set(of(PRODUCTION, "Deployment")), set(SERVICES))
        self.assertEqual(set(of(KIND, "Deployment")), set(SERVICES) | {"kafka", "postgres"})

    def test_production_brings_no_store_of_its_own(self):
        text = json.dumps(PRODUCTION)
        for word in ("kafka-native", "postgres:18", "standin", "helm.sh/hook"):
            self.assertNotIn(word, text)

    def test_memory_ports_and_users_are_those_of_the_service(self):
        for name, deployment in of(PRODUCTION, "Deployment").items():
            folder = ROOT / "services" / name
            if not folder.is_dir():
                continue  # still played by the stand-in
            with self.subTest(name):
                compose = yaml.safe_load((folder / "compose.yaml").read_text())["services"][name]
                [container] = pod(deployment)["containers"]
                self.assertEqual(container["resources"]["limits"]["memory"], compose["mem_limit"].upper() + "i")
                self.assertEqual(
                    {p["containerPort"] for p in container["ports"]}, {int(p.rsplit(":", 1)[1]) for p in compose["ports"]}
                )
                user = re.findall(r"^USER (\S+)", (folder / "Dockerfile").read_text(), re.M)[-1].split(":")[0]
                if user.isdigit():
                    self.assertEqual(pod(deployment)["securityContext"]["runAsUser"], int(user))

    def test_what_a_service_reads_is_given(self):
        """Every variable its compose.yaml sets has a value here too, except those that only make sense there."""
        elsewhere = {"OTEL_EXPORTER_OTLP_ENDPOINT", "CONTROL_ROOM_ORIGINS", "COPILOT_CLAUDE_URL"}
        for name, deployment in of(PRODUCTION, "Deployment").items():
            file = ROOT / "services" / name / "compose.yaml"
            if file.exists():
                wanted = yaml.safe_load(file.read_text())["services"][name].get("environment", {})
                with self.subTest(name):
                    self.assertLessEqual(set(wanted) - elsewhere, set(env(pod(deployment)["containers"][0])))

    def test_kafka_on_kind_is_that_of_compose(self):
        ours = env(pod(of(KIND, "Deployment")["kafka"])["containers"][0])
        theirs = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["kafka"]["environment"]
        listeners = {k for k in theirs if "LISTENER" in k and "NAME" not in k}  # there is no door for the host here
        self.assertEqual({k: v for k, v in ours.items() if k not in listeners}, {k: str(v) for k, v in theirs.items() if k not in listeners})

    def test_a_policy_closes_everything_first(self):
        for docs in (KIND, PRODUCTION):
            spec = of(docs, "NetworkPolicy")["nothing"]["spec"]
            self.assertEqual(spec, {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]})

    def test_every_door_is_open_on_both_sides(self):
        """An answer to one side only would be a rule that does nothing."""
        pods = set(SERVICES) | {"kafka", "postgres"}
        for docs in (KIND, PRODUCTION):
            out = {d for d in doors(docs, "egress") if d[1] in pods}
            inside = {d for d in doors(docs, "ingress") if d[0] in pods}
            self.assertEqual(out, inside)

    def test_the_doors_are_the_calls_the_services_make(self):
        proxied = re.search(r"map \$service \$port \{(.*?)\}", (ROOT / "services/control-room/nginx.conf").read_text(), re.S)[1]
        calls = {("control-room", name, int(port)) for name, port in re.findall(r"([a-z]+) (\d+);", proxied)}
        calls |= {("edge", "gateway", 7421), ("copilot", "pulse", 7440)}
        self.assertEqual({d for d in doors(PRODUCTION, "egress") if d[1] in SERVICES}, calls)

    def test_a_second_pod_comes_with_what_makes_it_useful(self):
        budgets = of(PRODUCTION, "PodDisruptionBudget")
        for name, deployment in of(PRODUCTION, "Deployment").items():
            several = deployment["spec"]["replicas"] > 1
            with self.subTest(name):
                self.assertEqual(several, name in budgets)
                self.assertEqual(several, "topologySpreadConstraints" in pod(deployment))
        self.assertEqual(set(budgets), {"control-room", "dispatch", "gateway"})

    def test_two_that_must_never_overlap_do_not(self):
        recreated = {n for n, d in of(PRODUCTION, "Deployment").items() if d["spec"]["strategy"]["type"] == "Recreate"}
        self.assertEqual(recreated, {"edge", "pulse"})

    def test_a_lost_kafka_never_restarts_a_pod(self):
        for name, deployment in of(PRODUCTION, "Deployment").items():
            [container] = pod(deployment)["containers"]
            with self.subTest(name):
                self.assertEqual(container["readinessProbe"]["httpGet"], {"path": "/healthz", "port": "http"})
                self.assertNotIn("httpGet", container["livenessProbe"])
                self.assertGreater(pod(deployment)["terminationGracePeriodSeconds"], container["lifecycle"]["preStop"]["sleep"]["seconds"] + 10)

    def test_devices_enter_only_at_the_gateway(self):
        balancers = {n: s["spec"] for n, s in of(PRODUCTION, "Service").items() if s["spec"].get("type", "ClusterIP") != "ClusterIP"}
        self.assertEqual({n: s["selector"][NAME] for n, s in balancers.items()}, {"gateway-devices": "gateway"})
        outside = {d for d in doors(PRODUCTION, "ingress") if d[0] not in SERVICES}
        self.assertEqual({(to, port) for _, to, port in outside}, {("gateway", 7421)})

    def test_the_clouds_know_the_same_names(self):
        """Service accounts and secrets carry the names the three Terraform configurations give rights to."""
        mounted = {
            ref
            for d in of(PRODUCTION, "Deployment").values()
            for ref in [e["valueFrom"]["secretKeyRef"]["name"] for e in pod(d)["containers"][0]["env"] or [] if "valueFrom" in e]
            + [v["secret"]["secretName"] for v in pod(d)["volumes"] or [] if "secret" in v]
        }
        accounts = set(of(PRODUCTION, "ServiceAccount")) - {"control-room"}  # it talks to no cloud service
        for cloud, secret, identity in (
            ("aws", "aws_secretsmanager_secret.main", "aws_eks_pod_identity_association.service"),
            ("azure", "azurerm_role_assignment.secret", "azurerm_federated_identity_credential.service"),
            ("gcp", "google_secret_manager_secret_iam_member.service", "google_service_account_iam_member.service"),
        ):
            found = {p: {r["index"] for r in PLANS[cloud]["resource_changes"] if r["address"].startswith(p + "[")} for p in (secret, identity)}
            with self.subTest(cloud):
                self.assertEqual(found[secret], mounted)
                self.assertEqual(found[identity], accounts)

    def test_the_schema_refuses(self):
        for change, said in (
            ("image.tag=latest", "/image/tag"),
            ("image.registry=", "/image/registry"),
            ("mode=staging", "/mode"),
            ("kafka.brokers=", "/kafka/brokers"),
            ("postgres.tls=false", "/postgres/tls"),
            ("outside.kafka.peers=null", "/outside/kafka"),
            ("services.ledger.user=0", "/services/ledger/user"),
            ("services.ledger.memory=1Gi", "/services/ledger/memory"),
            ("services.ledger.privileged=true", "/services/ledger"),
            ("services.ledger.uses={redis}", "/services/ledger/uses"),
            ("services.ledger.digest=sha256:12", "/services/ledger/digest"),
            ("services.copilot.calls.nobody=1", "copilot calls nobody, which is not in the list"),
        ):
            with self.subTest(change):
                run = subprocess.run(["helm", "template", "ballast", *HELM, "--set", change], capture_output=True, text=True)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(said, run.stderr)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
