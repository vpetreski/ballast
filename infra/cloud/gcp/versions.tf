terraform {
  required_version = "~> 1.17.3"
  required_providers {
    google = { source = "hashicorp/google", version = "8.12.0" }
    random = { source = "hashicorp/random", version = "3.9.1" }
  }
}

locals {
  labels = { project = var.name, environment = var.environment, managed_by = "terraform" }
}

provider "google" {
  project = var.project_id
  region  = var.region

  # The budget API belongs to a billing account and wants to know which project pays for the call.
  billing_project       = var.project_id
  user_project_override = true

  default_labels = local.labels
}
