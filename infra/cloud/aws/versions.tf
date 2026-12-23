terraform {
  required_version = "~> 1.17.3"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "6.75.0" }
    random = { source = "hashicorp/random", version = "3.9.1" }
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id] # the wrong profile stops here, before anything is read or made

  default_tags {
    tags = { project = var.name, environment = var.environment, managed_by = "terraform" }
  }
}
