locals {
  tags = { project = var.name, environment = var.environment, managed_by = "terraform" }
}

resource "azurerm_resource_group" "main" {
  name     = var.name
  location = var.location
  tags     = local.tags
}

# "AzureServices" lets AKS, Event Hubs, PostgreSQL and the disks use the key with an identity we gave a role. Everyone
# else needs the private endpoint, and so does Terraform: it has to run inside the network.
resource "azurerm_key_vault" "main" {
  name                          = "${var.name}-${var.suffix}"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = var.location
  tenant_id                     = var.tenant_id
  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  purge_protection_enabled      = true # Event Hubs and PostgreSQL refuse a key that could vanish
  public_network_access_enabled = false
  tags                          = local.tags
  network_acls {
    default_action = "Deny"
    bypass         = "AzureServices"
  }
}

# Whoever runs Terraform owns the subscription but, with RBAC, not yet the contents of its vault.
data "azurerm_client_config" "current" {}

resource "azurerm_role_assignment" "terraform" {
  for_each             = toset(["Key Vault Crypto Officer", "Key Vault Secrets Officer"])
  scope                = azurerm_key_vault.main.id
  role_definition_name = each.key
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_key_vault_key" "data" {
  name         = "data"
  key_vault_id = azurerm_key_vault.main.id
  key_type     = "RSA"
  key_size     = 3072
  key_opts     = ["decrypt", "encrypt", "unwrapKey", "wrapKey"]
  tags         = local.tags
  rotation_policy {
    automatic { time_after_creation = "P365D" }
  }
  depends_on = [azurerm_role_assignment.terraform, azurerm_private_endpoint.main, azurerm_private_dns_zone_virtual_network_link.main]
}

# It warns, it stops nothing.
resource "azurerm_consumption_budget_resource_group" "monthly" {
  name              = var.name
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.monthly_budget
  time_grain        = "Monthly"
  time_period { start_date = var.budget_start }

  dynamic "notification" {
    for_each = { Actual = 80, Forecasted = 100 }
    content {
      threshold_type = notification.key
      threshold      = notification.value
      operator       = "GreaterThan"
      contact_emails = var.budget_emails
    }
  }
}
