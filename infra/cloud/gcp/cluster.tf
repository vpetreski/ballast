# Autopilot: Google runs the nodes and bills the pods. Network policies and workload identity are always on.
resource "google_container_cluster" "main" {
  name                = var.name
  location            = var.region
  enable_autopilot    = true
  deletion_protection = true
  network             = google_compute_network.main.id
  subnetwork          = google_compute_subnetwork.main.id

  release_channel { channel = "REGULAR" }

  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = true
  }
  master_authorized_networks_config {}

  database_encryption {
    state    = "ENCRYPTED"
    key_name = google_kms_crypto_key.data.id
  }

  cluster_autoscaling {
    auto_provisioning_defaults {
      service_account   = google_service_account.node.email
      boot_disk_kms_key = google_kms_crypto_key.data.id
    }
  }

  # Lets a pod mount a secret with its own identity.
  secret_manager_config { enabled = true }

  depends_on = [google_kms_crypto_key_iam_member.google, google_project_iam_member.node]
}

# Without this the nodes run as the default account of the project.
resource "google_service_account" "node" {
  account_id   = "${var.name}-node"
  display_name = "Nodes of ${var.name}"
}

resource "google_project_iam_member" "node" {
  project = var.project_id
  role    = "roles/container.defaultNodeServiceAccount"
  member  = "serviceAccount:${google_service_account.node.email}"
}

resource "google_project_iam_member" "cluster_admins" {
  project = var.project_id
  role    = "roles/container.admin"
  member  = "group:${var.cluster_admin_group}"
}
