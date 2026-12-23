# What no plan may contain, on any of the three clouds. Input: a Terraform plan as JSON.
# A setting is refused unless the plan shows the safe value: one that is left out is refused as well.
package cloud

import rego.v1

resources := [r | some r in input.resource_changes; r.mode == "managed"; r.change.after != null]

# A rule that finds nothing to check has not passed.
deny contains "the plan is empty: nothing was checked" if count(resources) == 0

at(r, path) := object.get(r.change.after, path, null)

# A value may be known only after the apply. That it will be there is enough where any value will do.
given(r, path) if not at(r, path) in {null, "", []}

given(r, path) if object.get(r.change.after_unknown, path, false) == true

# --- Nothing is public

private := {
	"aws_db_instance": {"publicly_accessible": [["publicly_accessible"], false]},
	"aws_eks_cluster": {"public endpoint": [["vpc_config", 0, "endpoint_public_access"], false]},
	"azurerm_eventhub_namespace": {"public access": [["public_network_access_enabled"], false]},
	"azurerm_key_vault": {"public access": [["public_network_access_enabled"], false]},
	"azurerm_kubernetes_cluster": {
		"private control plane": [["private_cluster_enabled"], true],
		"public node addresses": [["default_node_pool", 0, "node_public_ip_enabled"], false],
	},
	"azurerm_postgresql_flexible_server": {"public access": [["public_network_access_enabled"], false]},
	"google_container_cluster": {
		"private control plane": [["private_cluster_config", 0, "enable_private_endpoint"], true],
		"private nodes": [["private_cluster_config", 0, "enable_private_nodes"], true],
	},
	"google_managed_kafka_cluster": {"public side": [["gcp_config", 0, "access_config", 0, "public_cluster_config"], []]},
	"google_sql_database_instance": {"public address": [["settings", 0, "ip_configuration", 0, "ipv4_enabled"], false]},
}

deny contains sprintf("%s: %s must be %v", [r.address, what, wanted]) if {
	some r in resources
	some what, [path, wanted] in private[r.type]
	at(r, path) != wanted
}

deny contains sprintf("%s: brokers must not be public", [r.address]) if {
	some r in resources
	r.type == "aws_msk_cluster"
	not at(r, ["broker_node_group_info", 0, "connectivity_info", 0, "public_access", 0, "type"]) in {null, "DISABLED"}
}

everywhere := {"0.0.0.0/0", "::/0", "*", "Internet", "Any"}

sources(r) := {s | some s in [at(r, ["cidr_ipv4"]), at(r, ["cidr_ipv6"])]} if r.type == "aws_vpc_security_group_ingress_rule"

sources(r) := {s | some rule in at(r, ["ingress"]); some key in {"cidr_blocks", "ipv6_cidr_blocks"}; some s in rule[key]} if {
	r.type in {"aws_security_group", "aws_default_security_group"}
}

sources(r) := {at(r, ["source_address_prefix"])} if {
	r.type == "azurerm_network_security_rule"
	at(r, ["direction"]) == "Inbound"
	at(r, ["access"]) == "Allow"
}

sources(r) := {s | some s in at(r, ["source_ranges"])} if r.type == "google_compute_firewall"

deny contains sprintf("%s: open to the whole internet", [r.address]) if {
	some r in resources
	count(sources(r) & everywhere) > 0
}

# --- Everything at rest is encrypted with our own key

own_key := {
	"aws_db_instance": [["kms_key_id"], ["master_user_secret_kms_key_id"]],
	"aws_eks_cluster": [["encryption_config", 0, "provider", 0, "key_arn"]],
	"aws_msk_cluster": [["encryption_info", 0, "encryption_at_rest_kms_key_arn"]],
	"azurerm_kubernetes_cluster": [["disk_encryption_set_id"], ["key_management_service", 0, "key_vault_key_id"]],
	"azurerm_postgresql_flexible_server": [["customer_managed_key", 0, "key_vault_key_id"]],
	"google_container_cluster": [
		["database_encryption", 0, "key_name"],
		["cluster_autoscaling", 0, "auto_provisioning_defaults", 0, "boot_disk_kms_key"],
	],
	"google_managed_kafka_cluster": [["gcp_config", 0, "kms_key"]],
	"google_secret_manager_secret": [["replication", 0, "user_managed", 0, "replicas", 0, "customer_managed_encryption", 0, "kms_key_name"]],
}

# The plan lists every argument of a resource, also those nobody set. So this one catches types that are not in the table.
key_arguments := {"kms_key_id", "kms_key_arn", "kms_key_name", "kms_master_key_id", "encryption_key_name", "key_vault_key_id"}

keys_of(r) := {path | some path in own_key[r.type]} | {[name] | some name in key_arguments; name in object.keys(r.change.after)}

deny contains sprintf("%s: %s must name our own key", [r.address, path[count(path) - 1]]) if {
	some r in resources
	some path in keys_of(r)
	not given(r, path)
}

deny contains sprintf("%s: storage must be encrypted", [r.address]) if {
	some r in resources
	"storage_encrypted" in object.keys(r.change.after)
	at(r, ["storage_encrypted"]) != true
}

# On Azure the namespace and its key are two resources.
deny contains sprintf("%s: no azurerm_eventhub_namespace_customer_managed_key in the plan", [r.address]) if {
	some r in resources
	r.type == "azurerm_eventhub_namespace"
	not "azurerm_eventhub_namespace_customer_managed_key" in {other.type | some other in resources}
}

# --- Everything on the wire is encrypted

deny contains sprintf("%s: Kafka must accept TLS only", [r.address]) if {
	some r in resources
	r.type == "aws_msk_cluster"
	at(r, ["encryption_info", 0, "encryption_in_transit", 0, "client_broker"]) != "TLS"
}

deny contains sprintf("%s: PostgreSQL must accept TLS only", [r.address]) if {
	some r in resources
	r.type == "google_sql_database_instance"
	at(r, ["settings", 0, "ip_configuration", 0, "ssl_mode"]) != "ENCRYPTED_ONLY"
}

deny contains sprintf("%s: rds.force_ssl must be 1", [r.address]) if {
	some r in resources
	r.type == "aws_db_parameter_group"
	not "1" in {p.value | some p in at(r, ["parameter"]); p.name == "rds.force_ssl"}
}

# --- No identity may do everything, and none has a key that could be copied

listed(x) := x if is_array(x)

listed(x) := [x] if is_string(x)

deny contains sprintf("%s: %s %q is a wildcard", [r.address, field, value]) if {
	some r in resources
	r.type in {"aws_iam_policy", "aws_iam_role_policy", "aws_iam_user_policy", "aws_iam_group_policy"}
	some statement in json.unmarshal(at(r, ["policy"])).Statement
	statement.Effect == "Allow"
	some field in {"Action", "Resource"}
	some value in listed(statement[field])
	contains(value, "*")
}

deny contains sprintf("%s: %s allows everything it does not name", [r.address, field]) if {
	some r in resources
	r.type in {"aws_iam_policy", "aws_iam_role_policy", "aws_iam_user_policy", "aws_iam_group_policy"}
	some statement in json.unmarshal(at(r, ["policy"])).Statement
	some field in {"NotAction", "NotResource"}
	field in object.keys(statement)
}

too_much := {
	"Owner", "Contributor", "User Access Administrator", "Role Based Access Control Administrator", # Azure
	"roles/owner", "roles/editor", "roles/viewer", # Google Cloud
}

deny contains sprintf("%s: %s is far more than one service needs", [r.address, role]) if {
	some r in resources
	some field in {"role", "role_definition_name"}
	role := at(r, [field])
	role in too_much
}

deny contains sprintf("%s: %s is far more than one service needs", [r.address, arn]) if {
	some r in resources
	r.type == "aws_iam_role_policy_attachment"
	arn := at(r, ["policy_arn"])
	regex.match(`(AdministratorAccess|PowerUserAccess|FullAccess)$`, arn)
}

deny contains sprintf("%s: a role must be named, so that it can be judged", [r.address]) if {
	some r in resources
	r.type == "azurerm_role_assignment"
	not is_string(at(r, ["role_definition_name"]))
}

deny contains sprintf("%s: %s is anybody", [r.address, member]) if {
	some r in resources
	member := at(r, ["member"])
	member in {"allUsers", "allAuthenticatedUsers"}
}

deny contains sprintf("%s: a key that lasts can be stolen; use workload identity", [r.address]) if {
	some r in resources
	r.type in {
		"aws_iam_access_key", "aws_iam_user", "azuread_application_password", "azuread_service_principal_password",
		"google_service_account_key", "google_storage_hmac_key",
	}
}

# --- No secret in the plan, and so none in the state

plaintext := {"password", "master_password", "administrator_password", "root_password", "secret_string", "secret_binary", "secret_data"}

deny contains sprintf("%s: %s would be readable in the state; use its write-only twin", [r.address, field]) if {
	some r in resources
	some field in plaintext
	given(r, [field])
}

deny contains sprintf("%s: value would be readable in the state; use value_wo", [r.address]) if {
	some r in resources
	r.type == "azurerm_key_vault_secret"
	given(r, ["value"])
}

# --- Everything says whose it is

# Azure takes tags on the resource. For AWS and Google Cloud the provider adds them: see configuration.rego.
deny contains sprintf("%s: tag %s is missing", [r.address, tag]) if {
	some r in resources
	startswith(r.type, "azurerm_")
	"tags" in object.keys(r.change.after)
	some tag in data.configuration.tags
	object.get(r.change.after, ["tags", tag], "") in {"", null}
}

deny contains sprintf("%s: label %s is missing", [r.address, tag]) if {
	some r in resources
	r.type == "google_sql_database_instance"
	some tag in data.configuration.tags
	object.get(r.change.after, ["settings", 0, "user_labels", tag], "") in {"", null}
}
