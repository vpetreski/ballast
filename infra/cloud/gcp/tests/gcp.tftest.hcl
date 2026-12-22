# No project, no credentials, no network: the provider is a mock that knows the real schema. "plan" is the only command used here.
mock_provider "google" {
  override_during = plan # for the types named below, invent computed values already in the plan: a random word each

  mock_resource "google_compute_network" {
    defaults = { id = "projects/ballast-test/global/networks/ballast" }
  }
  mock_resource "google_kms_crypto_key" {}
  mock_resource "google_secret_manager_secret" {}
  mock_resource "google_service_account" {
    defaults = { name = "projects/ballast-test/serviceAccounts/mocked" } # the email stays random, so accounts can be told apart
  }
}

variables {
  project_id          = "ballast-test"
  cluster_admin_group = "platform@example.com"
  billing_account     = "000000-AAAAAA-000000"
  monthly_budget      = 1000
}

run "plan" {
  command = plan

  assert {
    condition     = !google_sql_database_instance.main.settings[0].ip_configuration[0].ipv4_enabled && google_sql_database_instance.main.settings[0].ip_configuration[0].ssl_mode == "ENCRYPTED_ONLY"
    error_message = "The database must have no public address and refuse connections without TLS."
  }
  assert {
    condition     = google_sql_database_instance.main.encryption_key_name == google_kms_crypto_key.data.id && google_sql_database_instance.main.settings[0].availability_type == "REGIONAL"
    error_message = "The database must be encrypted with our own key and have a standby in another zone."
  }
  assert {
    condition     = google_managed_kafka_cluster.main.gcp_config[0].kms_key == google_kms_crypto_key.data.id && length(google_managed_kafka_cluster.main.gcp_config[0].access_config[0].public_cluster_config) == 0
    error_message = "Kafka must be encrypted with our own key and have no public side."
  }
  assert {
    condition     = google_container_cluster.main.private_cluster_config[0].enable_private_nodes && google_container_cluster.main.private_cluster_config[0].enable_private_endpoint
    error_message = "Neither the nodes nor the control plane may have a public address."
  }
  assert {
    condition     = google_container_cluster.main.database_encryption[0].key_name == google_kms_crypto_key.data.id && google_container_cluster.main.cluster_autoscaling[0].auto_provisioning_defaults[0].boot_disk_kms_key == google_kms_crypto_key.data.id
    error_message = "Kubernetes secrets and node disks must be encrypted with our own key."
  }
}

run "identities" {
  command = plan

  assert {
    condition     = toset([for m in google_service_account_iam_member.service : m.member]) == toset([for s in ["copilot", "dispatch", "edge", "forecast", "gateway", "ledger", "market", "members", "pulse"] : "serviceAccount:ballast-test.svc.id.goog[ballast/${s}]"])
    error_message = "Nine services, nine service accounts, one identity each."
  }
  assert {
    condition     = [for m in google_secret_manager_secret_iam_member.service : m.secret_id if m.member == "serviceAccount:${google_service_account.service["ledger"].email}"] == [google_secret_manager_secret.main["ledger-db"].id]
    error_message = "ledger must read its own database secret and no other."
  }
  assert {
    condition     = length(distinct([for m in google_secret_manager_secret_iam_member.service : m.secret_id])) == length(google_secret_manager_secret_iam_member.service)
    error_message = "Every secret must have exactly one reader."
  }
  # Who can give orders to batteries.
  assert {
    condition = [for e in google_managed_kafka_acl.main["topic/dispatch.commands.v1"].acl_entries : e.principal
    if e.operation == "WRITE"] == ["User:${google_service_account.service["dispatch"].email}"]
    error_message = "Only dispatch may write orders."
  }
  assert {
    condition     = alltrue([for t in google_managed_kafka_topic.main : contains(keys(google_managed_kafka_acl.main), "topic/${t.topic_id}")])
    error_message = "A topic without a rule is open to everyone who can connect."
  }
  assert {
    condition     = alltrue([for u in google_sql_user.service : u.password == null]) && alltrue([for v in google_secret_manager_secret_version.password : v.secret_data == null])
    error_message = "A password must never be in the plan or the state."
  }
}

run "topics" {
  command = plan

  assert {
    condition     = length(google_managed_kafka_topic.main) == 15 && alltrue([for t in google_managed_kafka_topic.main : t.replication_factor == 3])
    error_message = "Every topic of contracts/topics.toml, three copies each."
  }
  assert {
    condition     = google_managed_kafka_topic.main["device.evidence.v1"].configs["retention.ms"] == "7776000000" && google_managed_kafka_topic.main["ledger.postings.v1"].configs["cleanup.policy"] == "compact"
    error_message = "Evidence stays for ninety days, postings for ever."
  }
}

run "refuses_bad_values" {
  command = plan
  variables {
    project_id          = "Not Valid"
    network_cidr        = "10.0.0.0/24"
    cluster_admin_group = "group:platform@example.com"
    monthly_budget      = 0.5
  }
  expect_failures = [var.project_id, var.network_cidr, var.cluster_admin_group, var.monthly_budget]
}
