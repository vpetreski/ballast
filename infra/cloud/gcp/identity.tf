# One service account per service. GKE exchanges the pod's token for a short one of that account; no key exists that could leak.
locals {
  topics        = jsondecode(file("${path.module}/../topics.json"))
  services      = toset(flatten([for t in local.topics : concat([t.writer], t.readers)]))
  transactional = toset(["forecast"]) # publishes a forecast for all districts or none

  # Every secret has exactly one reader. The names are those of the Kubernetes Secrets the chart expects.
  secrets = merge(
    { for s in local.databases : "${s}-db" => s },
    { copilot-operator = "copilot", keys-dispatch = "dispatch", keys-gateway = "gateway", keys-edge = "edge" },
  )
  passwords = toset([for name in keys(local.secrets) : name if !startswith(name, "keys-")])

  # Managed Kafka lets everyone in where no rule exists, so every topic, group and transaction id gets one.
  # A writer may read its own topic: that is where forecast finds what it said before.
  kafka_rules = merge(
    { for name, t in local.topics : "topic/${name}" => concat(
      [{ service = t.writer, operation = "WRITE" }],
      [for s in concat([t.writer], t.readers) : { service = s, operation = "READ" }],
    ) },
    { for s in local.services : "consumerGroup/${s}" => [{ service = s, operation = "READ" }] },
    { for s in local.transactional : "transactionalId/${s}" => [{ service = s, operation = "WRITE" }] },
  )
}

resource "google_service_account" "service" {
  for_each     = local.services
  account_id   = "${var.name}-${each.key}"
  display_name = "${var.name}: ${each.key}"
}

resource "google_service_account_iam_member" "service" {
  for_each           = local.services
  service_account_id = google_service_account.service[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project_id}.svc.id.goog[ballast/${each.key}]"
  depends_on         = [google_container_cluster.main] # the first cluster creates the identity pool
}

# May connect. What it may read and write is the next resource.
resource "google_project_iam_member" "kafka" {
  for_each = local.services
  project  = var.project_id
  role     = "roles/managedkafka.client"
  member   = "serviceAccount:${google_service_account.service[each.key].email}"
}

resource "google_managed_kafka_acl" "main" {
  for_each = local.kafka_rules
  cluster  = google_managed_kafka_cluster.main.cluster_id
  location = var.region
  acl_id   = each.key
  dynamic "acl_entries" {
    for_each = each.value
    content {
      principal       = "User:${google_service_account.service[acl_entries.value.service].email}"
      operation       = acl_entries.value.operation
      permission_type = "ALLOW"
      host            = "*"
    }
  }
}

resource "google_secret_manager_secret" "main" {
  for_each            = setunion(keys(local.secrets), ["admin-db"]) # no service reads that one
  secret_id           = "${var.name}-${each.key}"
  deletion_protection = true
  replication {
    user_managed {
      replicas {
        location = var.region
        customer_managed_encryption { kms_key_name = google_kms_crypto_key.data.id }
      }
    }
  }
  depends_on = [google_kms_crypto_key_iam_member.google]
}

# Made during the run and written straight to where they are used: neither the plan nor the state ever holds a password.
# The keys-* secrets stay empty here. Whoever makes the signing key and the certificates puts them in.
ephemeral "random_password" "main" {
  for_each = setunion(local.passwords, ["admin-db"])
  length   = 40
  special  = false
}

resource "google_secret_manager_secret_version" "password" {
  for_each               = setunion(local.passwords, ["admin-db"])
  secret                 = google_secret_manager_secret.main[each.key].id
  secret_data_wo         = ephemeral.random_password.main[each.key].result
  secret_data_wo_version = "1" # raise it here and in data.tf to change the passwords
}

resource "google_secret_manager_secret_iam_member" "service" {
  for_each  = local.secrets
  secret_id = google_secret_manager_secret.main[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.service[each.value].email}"
}
