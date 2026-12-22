locals {
  databases = toset(["copilot", "dispatch", "ledger", "market", "members", "pulse"])
}

# Real Kafka, spread over three zones by Google.
resource "google_managed_kafka_cluster" "main" {
  cluster_id = var.name
  location   = var.region
  capacity_config {
    vcpu_count   = 3
    memory_bytes = 3 * 4 * 1024 * 1024 * 1024
  }
  gcp_config {
    kms_key = google_kms_crypto_key.data.id
    access_config {
      network_configs { subnet = google_compute_subnetwork.main.id }
    }
  }
  rebalance_config { mode = "AUTO_REBALANCE_ON_SCALE_UP" }
  depends_on = [google_kms_crypto_key_iam_member.google]
}

resource "google_managed_kafka_topic" "main" {
  for_each           = local.topics
  cluster            = google_managed_kafka_cluster.main.cluster_id
  location           = var.region
  topic_id           = each.key
  partition_count    = each.value.partitions
  replication_factor = 3
  configs = merge(
    { "compression.type" = "gzip" },
    each.value.retention_hours == null
    ? { "cleanup.policy" = "compact" }
    : { "cleanup.policy" = "delete", "retention.ms" = tostring(each.value.retention_hours * 3600000) }
  )
}

resource "google_sql_database_instance" "main" {
  name                = var.name
  region              = var.region
  database_version    = "POSTGRES_18"
  encryption_key_name = google_kms_crypto_key.data.id
  deletion_protection = true # against Terraform; the one below is against everyone

  settings {
    edition                     = "ENTERPRISE"
    tier                        = "db-custom-2-8192"
    availability_type           = "REGIONAL" # a standby in another zone
    deletion_protection_enabled = true
    user_labels                 = local.labels # the provider's default labels do not reach this field

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.main.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      backup_retention_settings { retained_backups = 14 }
    }
  }
  depends_on = [google_service_networking_connection.google_services, google_kms_crypto_key_iam_member.google]
}

# Only here can Terraform finish the job: a database per service and its user.
resource "google_sql_database" "service" {
  for_each        = local.databases
  name            = each.key
  instance        = google_sql_database_instance.main.name
  deletion_policy = "ABANDON" # removing a line here must never drop a ledger
}

resource "google_sql_user" "service" {
  for_each            = local.databases
  name                = each.key
  instance            = google_sql_database_instance.main.name
  password_wo         = ephemeral.random_password.main["${each.key}-db"].result
  password_wo_version = 1
  deletion_policy     = "ABANDON"
}
