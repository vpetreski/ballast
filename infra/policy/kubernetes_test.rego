# A deployment that passes, and one planted fault for each rule.
package kubernetes_test

import data.kubernetes
import rego.v1

good := {
	"kind": "Deployment",
	"metadata": {"name": "ledger", "labels": {"app.kubernetes.io/name": "ledger", "app.kubernetes.io/part-of": "ballast"}},
	"spec": {"template": {"spec": {
		"automountServiceAccountToken": false,
		"securityContext": {"runAsNonRoot": true, "runAsUser": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
		"containers": [{
			"name": "ledger",
			"image": "registry.example.com/ballast/ledger:1.4.0",
			"env": [
				{"name": "LEDGER_DB_PASSWORD", "valueFrom": {"secretKeyRef": {"name": "ledger-db", "key": "password"}}},
				{"name": "LEDGER_DB_URL", "value": "jdbc:postgresql://postgres:5432/ledger"},
			],
			"resources": {"requests": {"cpu": "50m", "memory": "400Mi"}, "limits": {"memory": "400Mi"}},
			"securityContext": {"readOnlyRootFilesystem": true, "allowPrivilegeEscalation": false, "capabilities": {"drop": ["ALL"]}},
		}],
	}}},
}

refused(object) := said if said := kubernetes.deny with input as object

test_a_good_deployment if refused(good) == set()

pod := "/spec/template/spec"

box := "/spec/template/spec/containers/0"

me := "Deployment/ledger: container ledger"

changes := [
	# root
	[concat("", [pod, "/securityContext/runAsNonRoot"]), false, " may run as root"],
	[concat("", [box, "/securityContext/runAsNonRoot"]), false, " may run as root"],
	[concat("", [pod, "/securityContext/runAsUser"]), 0, " needs a numeric user above 0"],
	[concat("", [box, "/securityContext/runAsUser"]), 0, " needs a numeric user above 0"],
	[concat("", [pod, "/securityContext/runAsUser"]), null, " needs a numeric user above 0"],
	[concat("", [box, "/securityContext/allowPrivilegeEscalation"]), true, " may gain rights"],
	[concat("", [box, "/securityContext/privileged"]), true, " is privileged"],
	[concat("", [box, "/securityContext/capabilities"]), {}, " keeps Linux capabilities"],
	[concat("", [box, "/securityContext/capabilities/add"]), ["NET_ADMIN"], " adds Linux capabilities"],
	[concat("", [pod, "/securityContext/seccompProfile"]), {"type": "Unconfined"}, " has no seccomp profile"],
	# filesystem
	[concat("", [box, "/securityContext/readOnlyRootFilesystem"]), false, " can write to its own image"],
	# limits
	[concat("", [box, "/resources/limits"]), {}, " has no resources.limits.memory"],
	[concat("", [box, "/resources/requests"]), {"memory": "400Mi"}, " has no resources.requests.cpu"],
	[concat("", [box, "/resources/requests"]), {"cpu": "50m"}, " has no resources.requests.memory"],
	# secrets
	[concat("", [box, "/env/0"]), {"name": "LEDGER_DB_PASSWORD", "value": "hunter2"}, ": LEDGER_DB_PASSWORD is a secret in plain text"],
	[concat("", [box, "/env/0"]), {"name": "SETTINGS", "value": "Host=postgres;Password=hunter2"}, ": SETTINGS carries a password"],
	[concat("", [box, "/env/0"]), {"name": "SETTINGS", "value": "postgresql://ledger:hunter2@postgres/ledger"}, ": SETTINGS carries a password"],
]

test_a_changed_field_is_refused if {
	every fault in changes {
		[path, value, said] := fault
		refused(json.patch(good, [{"op": "add", "path": path, "value": value}])) == {concat("", [me, said])}
	}
}

test_an_image_without_a_version_is_refused if {
	every image in ["ledger", "ledger:latest", "ledger:main", "registry:5000/ledger"] {
		object := json.patch(good, [{"op": "replace", "path": concat("", [box, "/image"]), "value": image}])
		refused(object) == {sprintf("%s: image %q has neither a digest nor a version", [me, image])}
	}
}

test_a_digest_is_a_version if {
	image := "ledger@sha256:11fde816adf384402de9f3e57aeaf2c3722ba0671610247817688d07441714b4"
	refused(json.patch(good, [{"op": "replace", "path": concat("", [box, "/image"]), "value": image}])) == set()
}

test_an_init_container_is_a_container if {
	refused(json.patch(good, [{"op": "add", "path": concat("", [pod, "/initContainers"]), "value": [{"name": "first", "image": "busybox"}]}])) == {
		"Deployment/ledger: container first can write to its own image",
		"Deployment/ledger: container first has no resources.limits.memory",
		"Deployment/ledger: container first has no resources.requests.cpu",
		"Deployment/ledger: container first has no resources.requests.memory",
		"Deployment/ledger: container first keeps Linux capabilities",
		"Deployment/ledger: container first may gain rights",
		"Deployment/ledger: container first: image \"busybox\" has neither a digest nor a version",
	}
}

test_the_pod_stays_apart_from_node_and_api if {
	refused(json.patch(good, [{"op": "add", "path": concat("", [pod, "/hostNetwork"]), "value": true}])) == {"Deployment/ledger: hostNetwork joins the pod to its node"}
	refused(json.patch(good, [{"op": "add", "path": concat("", [pod, "/volumes"]), "value": [{"name": "x", "hostPath": {"path": "/"}}]}])) == {"Deployment/ledger: volume x is a folder of the node"}
	refused(json.patch(good, [{"op": "remove", "path": concat("", [pod, "/automountServiceAccountToken"])}])) == {"Deployment/ledger: the pod gets a token for the Kubernetes API"}
}

test_every_kind_of_workload_is_seen if {
	bad := json.patch(good, [{"op": "replace", "path": concat("", [pod, "/securityContext/runAsNonRoot"]), "value": false}])
	every kind in ["StatefulSet", "DaemonSet", "Job"] {
		refused(object.union(bad, {"kind": kind})) == {sprintf("%s/ledger: container ledger may run as root", [kind])}
	}
	refused({"kind": "Pod", "metadata": good.metadata, "spec": bad.spec.template.spec}) == {"Pod/ledger: container ledger may run as root"}
	cron := {"kind": "CronJob", "metadata": good.metadata, "spec": {"jobTemplate": {"spec": bad.spec}}}
	refused(cron) == {"CronJob/ledger: container ledger may run as root"}
}

test_a_secret_in_a_manifest_is_refused if {
	refused({"kind": "Secret", "metadata": good.metadata}) == {"Secret/ledger: a chart must refer to secrets, never carry them"}
	refused({"kind": "ConfigMap", "metadata": good.metadata, "data": {"a.conf": "password = hunter2"}}) == {"ConfigMap/ledger: a.conf holds a secret"}
	refused({"kind": "ConfigMap", "metadata": good.metadata, "data": {"a.sh": "psql -v password=\"$DB\""}}) == set()
}

test_a_missing_label_is_refused if {
	refused(json.patch(good, [{"op": "remove", "path": "/metadata/labels/app.kubernetes.io~1part-of"}])) == {"Deployment/ledger: label app.kubernetes.io/part-of is missing"}
}
