resource "azurerm_kubernetes_cluster" "main" {
  name                      = var.name
  resource_group_name       = azurerm_resource_group.main.name
  location                  = var.location
  kubernetes_version        = var.kubernetes_version
  dns_prefix                = var.name
  sku_tier                  = "Standard" # the free tier promises no uptime
  automatic_upgrade_channel = "patch"
  node_os_upgrade_channel   = "NodeImage"
  tags                      = local.tags

  private_cluster_enabled             = true
  private_cluster_public_fqdn_enabled = false
  run_command_enabled                 = false # a way around the private endpoint
  local_account_disabled              = true
  oidc_issuer_enabled                 = true
  workload_identity_enabled           = true
  disk_encryption_set_id              = azurerm_disk_encryption_set.nodes.id

  azure_active_directory_role_based_access_control {
    azure_rbac_enabled = true
    tenant_id          = var.tenant_id
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }

  # Cilium enforces the network policies of the chart.
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium"
    outbound_type       = "userAssignedNATGateway"
  }

  # Without a version in the key's id AKS follows the rotation by itself.
  key_management_service {
    key_vault_key_id         = azurerm_key_vault_key.data.versionless_id
    key_vault_id             = azurerm_key_vault.main.id
    key_vault_network_access = "Private"
  }

  # Mounts secrets from Key Vault with the identity of the pod that asks.
  key_vault_secrets_provider {
    secret_rotation_enabled = true
  }

  node_provisioning_profile { mode = "Manual" }

  default_node_pool {
    name                        = "main"
    vm_size                     = "Standard_D4ds_v5"
    vnet_subnet_id              = azurerm_subnet.nodes.id
    zones                       = ["1", "2", "3"]
    auto_scaling_enabled        = true
    min_count                   = 3
    max_count                   = 6
    node_public_ip_enabled      = false
    temporary_name_for_rotation = "rotating"
    tags                        = local.tags
    upgrade_settings { max_surge = "33%" }
  }

  depends_on = [
    azurerm_role_assignment.cluster,
    azurerm_role_assignment.data_key,
    azurerm_subnet_nat_gateway_association.nodes,
    azurerm_nat_gateway_public_ip_association.main,
  ]
}

resource "azurerm_disk_encryption_set" "nodes" {
  name                      = "${var.name}-nodes"
  resource_group_name       = azurerm_resource_group.main.name
  location                  = var.location
  key_vault_key_id          = azurerm_key_vault_key.data.versionless_id
  auto_key_rotation_enabled = true
  tags                      = local.tags
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.data.id]
  }
  depends_on = [azurerm_role_assignment.data_key]
}

resource "azurerm_user_assigned_identity" "cluster" {
  name                = "${var.name}-cluster"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  tags                = local.tags
}

# What AKS needs outside its own resource group: the subnet of its nodes, the disk key, and the vault with the key for its secrets.
resource "azurerm_role_assignment" "cluster" {
  for_each = {
    network = { role = "Network Contributor", scope = azurerm_subnet.nodes.id }
    disks   = { role = "Reader", scope = azurerm_disk_encryption_set.nodes.id }
    key     = { role = "Key Vault Crypto User", scope = azurerm_key_vault.main.id } # it holds one key
    vault   = { role = "Key Vault Contributor", scope = azurerm_key_vault.main.id } # manages the vault, reads no secret
  }
  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "cluster_admins" {
  scope                = azurerm_kubernetes_cluster.main.id
  role_definition_name = "Azure Kubernetes Service RBAC Cluster Admin"
  principal_id         = var.cluster_admin_group_id
  principal_type       = "Group"
}
