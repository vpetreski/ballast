# Every rule against the real plans (data.plans, written by check.sh): as they are, they pass; with one planted fault, that fault is
# the only thing refused.
package cloud_test

import data.cloud
import rego.v1

# Only the resource that is changed, because fifty faults times a hundred resources take minutes. One rule looks at two.
planted(plan, address, path, value) := {"resource_changes": array.concat(
	[json.patch(r, [{"op": "add", "path": concat("/", ["/change/after", path]), "value": value}]) |
		some r in plan.resource_changes
		r.address == address
	],
	[r | some r in plan.resource_changes; r.type == "azurerm_eventhub_namespace_customer_managed_key"],
)}

added(plan, type, after) := {"resource_changes": array.concat(plan.resource_changes, [{
	"address": "planted", "mode": "managed", "type": type, "change": {"after": after, "after_unknown": {}},
}])}

refused(plan) := said if said := cloud.deny with input as plan

test_the_plans_as_they_are if {
	every name in {"aws", "azure", "gcp"} {
		count(data.plans[name].resource_changes) > 50
		refused(data.plans[name]) == set()
	}
}

test_an_empty_plan_is_no_success if refused({"resource_changes": []}) == {"the plan is empty: nothing was checked"}

policy(statement) := json.marshal({"Version": "2012-10-17", "Statement": [object.union({"Effect": "Allow"}, statement)]})

# cloud, resource, argument, planted value, what must be said
changes := [
	# public
	["aws", "aws_db_instance.main", "publicly_accessible", true, "publicly_accessible must be false"],
	["aws", "aws_db_instance.main", "publicly_accessible", null, "publicly_accessible must be false"],
	["aws", "aws_eks_cluster.main", "vpc_config/0/endpoint_public_access", true, "public endpoint must be false"],
	["aws", "aws_msk_cluster.main", "broker_node_group_info/0/connectivity_info", [{"public_access": [{"type": "SERVICE_PROVIDED_EIPS"}]}], "brokers must not be public"],
	["aws", "aws_vpc_security_group_ingress_rule.store[\"postgres\"]", "cidr_ipv4", "0.0.0.0/0", "open to the whole internet"],
	["aws", "aws_security_group.store[\"kafka\"]", "ingress", [{"cidr_blocks": ["0.0.0.0/0"], "ipv6_cidr_blocks": []}], "open to the whole internet"],
	["azure", "azurerm_postgresql_flexible_server.main", "public_network_access_enabled", true, "public access must be false"],
	["azure", "azurerm_eventhub_namespace.main", "public_network_access_enabled", true, "public access must be false"],
	["azure", "azurerm_key_vault.main", "public_network_access_enabled", true, "public access must be false"],
	["azure", "azurerm_kubernetes_cluster.main", "private_cluster_enabled", false, "private control plane must be true"],
	["azure", "azurerm_kubernetes_cluster.main", "default_node_pool/0/node_public_ip_enabled", true, "public node addresses must be false"],
	["gcp", "google_sql_database_instance.main", "settings/0/ip_configuration/0/ipv4_enabled", true, "public address must be false"],
	["gcp", "google_container_cluster.main", "private_cluster_config/0/enable_private_endpoint", false, "private control plane must be true"],
	["gcp", "google_container_cluster.main", "private_cluster_config/0/enable_private_nodes", false, "private nodes must be true"],
	["gcp", "google_managed_kafka_cluster.main", "gcp_config/0/access_config/0/public_cluster_config", [{}], "public side must be []"],
	# encrypted at rest
	["aws", "aws_db_instance.main", "storage_encrypted", false, "storage must be encrypted"],
	["aws", "aws_db_instance.main", "kms_key_id", null, "kms_key_id must name our own key"],
	["aws", "aws_cloudwatch_log_group.main[\"kafka\"]", "kms_key_id", null, "kms_key_id must name our own key"],
	["aws", "aws_secretsmanager_secret.main[\"ledger-db\"]", "kms_key_id", null, "kms_key_id must name our own key"],
	["aws", "aws_eks_cluster.main", "encryption_config", [], "key_arn must name our own key"],
	["aws", "aws_msk_cluster.main", "encryption_info/0/encryption_at_rest_kms_key_arn", null, "encryption_at_rest_kms_key_arn must name our own key"],
	["azure", "azurerm_postgresql_flexible_server.main", "customer_managed_key", [], "key_vault_key_id must name our own key"],
	["azure", "azurerm_kubernetes_cluster.main", "key_management_service", [], "key_vault_key_id must name our own key"],
	["azure", "azurerm_kubernetes_cluster.main", "disk_encryption_set_id", null, "disk_encryption_set_id must name our own key"],
	["gcp", "google_sql_database_instance.main", "encryption_key_name", null, "encryption_key_name must name our own key"],
	["gcp", "google_container_cluster.main", "database_encryption", [], "key_name must name our own key"],
	["gcp", "google_container_cluster.main", "cluster_autoscaling", [], "boot_disk_kms_key must name our own key"],
	["gcp", "google_managed_kafka_cluster.main", "gcp_config/0/kms_key", null, "kms_key must name our own key"],
	["gcp", "google_secret_manager_secret.main[\"ledger-db\"]", "replication", [{"auto": [{}]}], "kms_key_name must name our own key"],
	# encrypted on the wire
	["aws", "aws_msk_cluster.main", "encryption_info/0/encryption_in_transit/0/client_broker", "TLS_PLAINTEXT", "Kafka must accept TLS only"],
	["aws", "aws_db_parameter_group.main", "parameter", [], "rds.force_ssl must be 1"],
	["gcp", "google_sql_database_instance.main", "settings/0/ip_configuration/0/ssl_mode", "ALLOW_UNENCRYPTED_AND_ENCRYPTED", "PostgreSQL must accept TLS only"],
	# identities
	["aws", "aws_iam_role_policy.kafka[\"ledger\"]", "policy", policy({"Action": "kafka-cluster:*", "Resource": "arn:x"}), "Action \"kafka-cluster:*\" is a wildcard"],
	["aws", "aws_iam_role_policy.secrets[\"ledger\"]", "policy", policy({"Action": ["secretsmanager:GetSecretValue"], "Resource": ["*"]}), "Resource \"*\" is a wildcard"],
	["aws", "aws_iam_role_policy.secrets[\"ledger\"]", "policy", policy({"NotAction": "iam:PassRole", "Resource": "arn:x"}), "NotAction allows everything it does not name"],
	["aws", "aws_iam_role_policy_attachment.node[\"AmazonEKSWorkerNodeMinimalPolicy\"]", "policy_arn", "arn:aws:iam::aws:policy/AdministratorAccess", "arn:aws:iam::aws:policy/AdministratorAccess is far more than one service needs"],
	["azure", "azurerm_role_assignment.secret[\"ledger-db\"]", "role_definition_name", "Owner", "Owner is far more than one service needs"],
	["azure", "azurerm_role_assignment.secret[\"ledger-db\"]", "role_definition_name", null, "a role must be named, so that it can be judged"],
	["gcp", "google_project_iam_member.kafka[\"ledger\"]", "role", "roles/editor", "roles/editor is far more than one service needs"],
	["gcp", "google_secret_manager_secret_iam_member.service[\"ledger-db\"]", "member", "allAuthenticatedUsers", "allAuthenticatedUsers is anybody"],
	# secrets
	["aws", "aws_secretsmanager_secret_version.password[\"ledger-db\"]", "secret_string", "in the open", "secret_string would be readable in the state; use its write-only twin"],
	["aws", "aws_db_instance.main", "password", "in the open", "password would be readable in the state; use its write-only twin"],
	["azure", "azurerm_postgresql_flexible_server.main", "administrator_password", "in the open", "administrator_password would be readable in the state; use its write-only twin"],
	["azure", "azurerm_key_vault_secret.main[\"ledger-db\"]", "value", "in the open", "value would be readable in the state; use value_wo"],
	["gcp", "google_sql_database_instance.main", "root_password", "in the open", "root_password would be readable in the state; use its write-only twin"],
	["gcp", "google_sql_user.admin", "password", "in the open", "password would be readable in the state; use its write-only twin"],
	["gcp", "google_secret_manager_secret_version.password[\"ledger-db\"]", "secret_data", "in the open", "secret_data would be readable in the state; use its write-only twin"],
	# tags
	["azure", "azurerm_kubernetes_cluster.main", "tags", {"project": "ballast", "environment": "test"}, "tag managed_by is missing"],
	["gcp", "google_sql_database_instance.main", "settings/0/user_labels", {"project": "ballast", "managed_by": "terraform"}, "label environment is missing"],
]

test_a_changed_argument_is_refused if {
	every fault in changes {
		[name, address, path, value, said] := fault
		seen := refused(planted(data.plans[name], address, path, value))
		seen == {sprintf("%s: %s", [address, said])}
	}
}

additions := [
	["azure", "azurerm_network_security_rule", {"direction": "Inbound", "access": "Allow", "source_address_prefix": "*"}, "open to the whole internet"],
	["gcp", "google_compute_firewall", {"source_ranges": ["0.0.0.0/0"]}, "open to the whole internet"],
	["aws", "aws_iam_access_key", {"user": "ledger"}, "a key that lasts can be stolen; use workload identity"],
	["gcp", "google_service_account_key", {}, "a key that lasts can be stolen; use workload identity"],
	["aws", "aws_sqs_queue", {"kms_master_key_id": null}, "kms_master_key_id must name our own key"], # a type no table names
]

test_an_added_resource_is_refused if {
	every fault in additions {
		[name, type, after, said] := fault
		refused(added(data.plans[name], type, after)) == {sprintf("planted: %s", [said])}
	}
}

test_event_hubs_without_a_key_is_refused if {
	plan := {"resource_changes": [r |
		some r in data.plans.azure.resource_changes
		r.type != "azurerm_eventhub_namespace_customer_managed_key"
	]}
	refused(plan) == {"azurerm_eventhub_namespace.main: no azurerm_eventhub_namespace_customer_managed_key in the plan"}
}
