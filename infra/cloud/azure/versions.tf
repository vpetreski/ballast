terraform {
  required_version = "~> 1.17.3"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "5.16.0" }
    random  = { source = "hashicorp/random", version = "3.9.1" }
  }
}

provider "azurerm" {
  subscription_id = var.subscription_id
  tenant_id       = var.tenant_id
  features {}
}
