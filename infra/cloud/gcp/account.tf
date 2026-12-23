locals {
  # Google's own services open the key as these accounts. Google creates each one when its service is first used, and a new project has
  # not used any: create them once with "gcloud beta services identity create", which only the google-beta provider can do from here.
  key_users = {
    cluster = "container-engine-robot"
    disks   = "compute-system"
    kafka   = "gcp-sa-managedkafka"
    sql     = "gcp-sa-cloud-sql"
    secrets = "gcp-sa-secretmanager"
  }
}

data "google_project" "main" {}

resource "google_project_service" "api" {
  for_each = toset([
    "billingbudgets", "cloudkms", "compute", "container", "managedkafka", "secretmanager", "servicenetworking", "sqladmin",
  ])
  service            = "${each.key}.googleapis.com"
  disable_on_destroy = false
}

resource "google_kms_key_ring" "main" {
  name       = var.name
  location   = var.region
  depends_on = [google_project_service.api]
}

resource "google_kms_crypto_key" "data" {
  name            = "data"
  key_ring        = google_kms_key_ring.main.id
  rotation_period = "7776000s" # 90 days
  lifecycle { prevent_destroy = true }
}

resource "google_kms_crypto_key_iam_member" "google" {
  for_each      = local.key_users
  crypto_key_id = google_kms_crypto_key.data.id
  role          = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
  member        = "serviceAccount:service-${data.google_project.main.number}@${each.value}.iam.gserviceaccount.com"
}

# It warns, it stops nothing.
resource "google_billing_budget" "monthly" {
  billing_account = var.billing_account
  display_name    = var.name
  budget_filter {
    projects        = ["projects/${data.google_project.main.number}"]
    calendar_period = "MONTH"
  }
  amount {
    specified_amount { units = tostring(var.monthly_budget) }
  }
  threshold_rules { threshold_percent = 0.8 }
  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }
  depends_on = [google_project_service.api]
}
