# What no rendered manifest may contain. Input: one Kubernetes object.
package kubernetes

import rego.v1

pod := input.spec if input.kind == "Pod"

pod := input.spec.template.spec if input.kind in {"Deployment", "StatefulSet", "DaemonSet", "Job"}

pod := input.spec.jobTemplate.spec.template.spec if input.kind == "CronJob"

containers := [c | some key in ["initContainers", "containers"]; some c in pod[key]]

here(c) := sprintf("%s/%s: container %s", [input.kind, input.metadata.name, c.name])

# --- No container as root, or on the way there

# What the container says wins over what its pod says.
effective(c, field) := object.get(c, ["securityContext", field], object.get(pod, ["securityContext", field], null))

deny contains sprintf("%s may run as root", [here(c)]) if {
	some c in containers
	effective(c, "runAsNonRoot") != true
}

deny contains sprintf("%s needs a numeric user above 0", [here(c)]) if {
	some c in containers
	not effective(c, "runAsUser") > 0
}

deny contains sprintf("%s needs a numeric user above 0", [here(c)]) if {
	some c in containers
	not is_number(effective(c, "runAsUser"))
}

deny contains sprintf("%s may gain rights", [here(c)]) if {
	some c in containers
	object.get(c, ["securityContext", "allowPrivilegeEscalation"], true) != false
}

deny contains sprintf("%s keeps Linux capabilities", [here(c)]) if {
	some c in containers
	not "ALL" in object.get(c, ["securityContext", "capabilities", "drop"], [])
}

deny contains sprintf("%s adds Linux capabilities", [here(c)]) if {
	some c in containers
	count(object.get(c, ["securityContext", "capabilities", "add"], [])) > 0
}

deny contains sprintf("%s is privileged", [here(c)]) if {
	some c in containers
	object.get(c, ["securityContext", "privileged"], false) != false
}

deny contains sprintf("%s has no seccomp profile", [here(c)]) if {
	some c in containers
	not object.get(effective(c, "seccompProfile"), "type", "") in {"RuntimeDefault", "Localhost"}
}

deny contains sprintf("%s/%s: %s joins the pod to its node", [input.kind, input.metadata.name, field]) if {
	some field in {"hostNetwork", "hostPID", "hostIPC"}
	pod[field] != false
}

deny contains sprintf("%s/%s: volume %s is a folder of the node", [input.kind, input.metadata.name, volume.name]) if {
	some volume in pod.volumes
	volume.hostPath
}

# --- Read-only root filesystem

deny contains sprintf("%s can write to its own image", [here(c)]) if {
	some c in containers
	object.get(c, ["securityContext", "readOnlyRootFilesystem"], false) != true
}

# --- Limits. None for the processor on purpose: a request shares it fairly, a limit only slows a service down.

deny contains sprintf("%s has no resources.%s", [here(c), concat(".", path)]) if {
	some c in containers
	some path in [["limits", "memory"], ["requests", "memory"], ["requests", "cpu"]]
	object.get(c, array.concat(["resources"], path), null) == null
}

# --- Images by digest or by a tag that names a version

pinned(image) if regex.match(`@sha256:[0-9a-f]{64}$`, image)

pinned(image) if {
	tag := regex.find_all_string_submatch_n(`:([A-Za-z0-9_][A-Za-z0-9_.-]*)$`, image, 1)[0][1]
	regex.match(`[0-9]`, tag)
}

deny contains sprintf("%s: image %q has neither a digest nor a version", [here(c), c.image]) if {
	some c in containers
	not pinned(c.image)
}

# --- No secret in plain text

secret_name := `(?i)(password|passwd|secret|token|api_?key|private_?key|credential)`

deny contains sprintf("%s: %s is a secret in plain text", [here(c), variable.name]) if {
	some c in containers
	some variable in c.env
	regex.match(secret_name, variable.name)
	object.get(variable, "value", "") != ""
}

secret_text := `(?i)(-----BEGIN [A-Z ]*PRIVATE KEY-----|password(\s*=|:)\s*["']?[^\s"'$;{]|://[^/\s:@]+:[^/\s@$]+@)`

deny contains sprintf("%s: %s carries a password", [here(c), variable.name]) if {
	some c in containers
	some variable in c.env
	regex.match(secret_text, object.get(variable, "value", ""))
}

deny contains sprintf("ConfigMap/%s: %s holds a secret", [input.metadata.name, file]) if {
	input.kind == "ConfigMap"
	some file, text in input.data
	regex.match(secret_text, text)
}

deny contains sprintf("Secret/%s: a chart must refer to secrets, never carry them", [input.metadata.name]) if input.kind == "Secret"

# --- The token of the cluster's own API: no service here needs it

deny contains sprintf("%s/%s: the pod gets a token for the Kubernetes API", [input.kind, input.metadata.name]) if {
	pod
	object.get(pod, "automountServiceAccountToken", true) != false
}

# --- Everything says whose it is

deny contains sprintf("%s/%s: label %s is missing", [input.kind, input.metadata.name, label]) if {
	some label in {"app.kubernetes.io/name", "app.kubernetes.io/part-of"}
	object.get(input, ["metadata", "labels", label], "") == ""
}
