locals {
  databases = toset(["copilot", "dispatch", "ledger", "market", "members", "pulse"])
}

# The identity with which Event Hubs, PostgreSQL and the disks open the key.
resource "azurerm_user_assigned_identity" "data" {
  name                = "${var.name}-data"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "data_key" {
  scope                = azurerm_key_vault_key.data.resource_versionless_id
  role_definition_name = "Key Vault Crypto Service Encryption User"
  principal_id         = azurerm_user_assigned_identity.data.principal_id
  principal_type       = "ServicePrincipal"
}

# Not Kafka, but it speaks the protocol. Premium is no luxury here: Standard holds ten topics for seven days and has neither
# transactions nor compression, and this system has fifteen topics, keeps some for ninety days, and uses both.
resource "azurerm_eventhub_namespace" "main" {
  name                          = "${var.name}-${var.suffix}"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = var.location
  sku                           = "Premium"
  capacity                      = 1
  local_authentication_enabled  = false # no shared keys: Entra identities only
  public_network_access_enabled = false
  minimum_tls_version           = "1.2"
  tags                          = local.tags
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.data.id]
  }
}

resource "azurerm_eventhub_namespace_customer_managed_key" "main" {
  eventhub_namespace_id     = azurerm_eventhub_namespace.main.id
  key_vault_key_ids         = [azurerm_key_vault_key.data.versionless_id]
  user_assigned_identity_id = azurerm_user_assigned_identity.data.id
  depends_on                = [azurerm_role_assignment.data_key]
}

resource "azurerm_eventhub" "topic" {
  for_each        = local.topics
  name            = each.key
  namespace_id    = azurerm_eventhub_namespace.main.id
  partition_count = each.value.partitions
  retention_description {
    cleanup_policy                    = each.value.retention_hours == null ? "Compact" : "Delete"
    retention_time_in_hours           = each.value.retention_hours
    tombstone_retention_time_in_hours = each.value.retention_hours == null ? 24 : null
  }
}

resource "azurerm_postgresql_flexible_server" "main" {
  name                          = "${var.name}-${var.suffix}"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = var.location
  version                       = "18"
  sku_name                      = "GP_Standard_D2ds_v5"
  storage_mb                    = 131072
  auto_grow_enabled             = true
  backup_retention_days         = 14
  zone                          = "1"
  delegated_subnet_id           = azurerm_subnet.postgres.id
  private_dns_zone_id           = azurerm_private_dns_zone.main["postgres"].id
  public_network_access_enabled = false
  tags                          = local.tags

  administrator_login               = "ballast_admin"
  administrator_password_wo         = ephemeral.random_password.main["admin-db"].result
  administrator_password_wo_version = 1

  authentication {
    password_auth_enabled         = true # what the services speak today
    active_directory_auth_enabled = false
  }
  high_availability {
    mode                      = "ZoneRedundant"
    standby_availability_zone = "2"
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.data.id]
  }
  customer_managed_key {
    key_vault_key_id                  = azurerm_key_vault_key.data.versionless_id
    primary_user_assigned_identity_id = azurerm_user_assigned_identity.data.id
  }

  lifecycle {
    prevent_destroy = true
    ignore_changes  = [zone, high_availability[0].standby_availability_zone] # they swap when it fails over
  }
  depends_on = [azurerm_role_assignment.data_key, azurerm_private_dns_zone_virtual_network_link.main]
}

# The databases. Their owners are roles inside PostgreSQL, which no Azure resource makes: see "A database per service" in ../README.md.
resource "azurerm_postgresql_flexible_server_database" "service" {
  for_each  = local.databases
  name      = each.key
  server_id = azurerm_postgresql_flexible_server.main.id
  lifecycle { prevent_destroy = true }
}
