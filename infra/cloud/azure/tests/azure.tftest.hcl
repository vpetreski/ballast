# No subscription, no credentials, no network: the provider is a mock that knows the real schema. "plan" is the only command used here.
mock_provider "azurerm" {
  override_during = plan # for the types named below, invent computed values already in the plan: ids and scopes can be compared

  # The provider checks the shape of every id, so the mocks need plausible ones.
  mock_data "azurerm_client_config" {
    defaults = { object_id = "00000000-0000-0000-0000-00000000000a" }
  }
  mock_resource "azurerm_resource_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast" }
  }
  mock_resource "azurerm_virtual_network" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.Network/virtualNetworks/ballast" }
  }
  mock_resource "azurerm_subnet" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.Network/virtualNetworks/ballast/subnets/mocked" }
  }
  mock_resource "azurerm_nat_gateway" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.Network/natGateways/ballast" }
  }
  mock_resource "azurerm_public_ip" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.Network/publicIPAddresses/outbound" }
  }
  mock_resource "azurerm_private_dns_zone" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.Network/privateDnsZones/mocked" }
  }
  mock_resource "azurerm_key_vault" {
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.KeyVault/vaults/ballast-test1"
      vault_uri = "https://ballast-test1.vault.azure.net/"
    }
  }
  mock_resource "azurerm_key_vault_key" {
    defaults = {
      versionless_id          = "https://ballast-test1.vault.azure.net/keys/data"
      resource_versionless_id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.KeyVault/vaults/ballast-test1/keys/data"
    }
  }
  mock_resource "azurerm_key_vault_secret" {
    defaults = { resource_versionless_id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.KeyVault/vaults/ballast-test1/secrets/mocked" }
  }
  mock_resource "azurerm_eventhub" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.EventHub/namespaces/ballast-test1/eventhubs/mocked" }
  }
  mock_resource "azurerm_disk_encryption_set" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.Compute/diskEncryptionSets/nodes" }
  }
  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.ManagedIdentity/userAssignedIdentities/mocked"
      principal_id = "00000000-0000-0000-0000-00000000000b"
      client_id    = "00000000-0000-0000-0000-00000000000c"
    }
  }
  mock_resource "azurerm_eventhub_namespace" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.EventHub/namespaces/ballast-test1" }
  }
  mock_resource "azurerm_postgresql_flexible_server" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.DBforPostgreSQL/flexibleServers/ballast-test1" }
  }
  mock_resource "azurerm_kubernetes_cluster" {
    defaults = {
      id              = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.ContainerService/managedClusters/ballast"
      oidc_issuer_url = "https://northeurope.oic.prod-aks.azure.com/mocked/"
    }
  }
}

variables {
  subscription_id        = "00000000-0000-0000-0000-000000000001"
  tenant_id              = "00000000-0000-0000-0000-000000000002"
  suffix                 = "test1"
  cluster_admin_group_id = "00000000-0000-0000-0000-000000000003"
  monthly_budget         = 1000
  budget_start           = "2027-01-01T00:00:00Z"
  budget_emails          = ["platform@example.com"]
}

run "plan" {
  command = plan

  assert {
    condition     = !azurerm_postgresql_flexible_server.main.public_network_access_enabled && azurerm_postgresql_flexible_server.main.delegated_subnet_id == azurerm_subnet.postgres.id
    error_message = "The database must be reachable only through its own subnet."
  }
  assert {
    condition     = azurerm_postgresql_flexible_server.main.customer_managed_key[0].key_vault_key_id == azurerm_key_vault_key.data.versionless_id && azurerm_postgresql_flexible_server.main.high_availability[0].mode == "ZoneRedundant"
    error_message = "The database must be encrypted with our own key and have a standby in another zone."
  }
  assert {
    condition     = !azurerm_eventhub_namespace.main.local_authentication_enabled && !azurerm_eventhub_namespace.main.public_network_access_enabled && !azurerm_key_vault.main.public_network_access_enabled
    error_message = "Event Hubs and Key Vault must have no public side, and Event Hubs no shared keys."
  }
  assert {
    condition     = azurerm_eventhub_namespace_customer_managed_key.main.key_vault_key_ids == toset([azurerm_key_vault_key.data.versionless_id])
    error_message = "Event Hubs must be encrypted with our own key."
  }
  assert {
    condition     = azurerm_kubernetes_cluster.main.private_cluster_enabled && azurerm_kubernetes_cluster.main.local_account_disabled && !azurerm_kubernetes_cluster.main.run_command_enabled
    error_message = "The cluster must have no public endpoint and no way around Entra."
  }
  assert {
    condition     = !azurerm_kubernetes_cluster.main.default_node_pool[0].node_public_ip_enabled && alltrue([for s in [azurerm_subnet.nodes, azurerm_subnet.endpoints, azurerm_subnet.postgres] : !s.default_outbound_access_enabled])
    error_message = "No node may have a public address, and nothing may leave except through the NAT gateway."
  }
}

run "identities" {
  command = plan

  # Ids that can be told apart, for the resources that matter below.
  override_resource {
    override_during = plan
    target          = azurerm_key_vault_secret.main["ledger-db"]
    values          = { resource_versionless_id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.KeyVault/vaults/ballast-test1/secrets/ledger-db" }
  }
  override_resource {
    override_during = plan
    target          = azurerm_key_vault_secret.main["keys-gateway"]
    values          = { resource_versionless_id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.KeyVault/vaults/ballast-test1/secrets/keys-gateway" }
  }
  override_resource {
    override_during = plan
    target          = azurerm_user_assigned_identity.service["ledger"]
    values          = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.ManagedIdentity/userAssignedIdentities/ledger", principal_id = "00000000-0000-0000-0000-0000000000a1", client_id = "00000000-0000-0000-0000-0000000000a2" }
  }
  override_resource {
    override_during = plan
    target          = azurerm_user_assigned_identity.service["dispatch"]
    values          = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.ManagedIdentity/userAssignedIdentities/dispatch", principal_id = "00000000-0000-0000-0000-0000000000d1", client_id = "00000000-0000-0000-0000-0000000000d2" }
  }
  override_resource {
    override_during = plan
    target          = azurerm_eventhub.topic["dispatch.commands.v1"]
    values          = { id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.EventHub/namespaces/ballast-test1/eventhubs/dispatch.commands.v1" }
  }

  assert {
    condition     = toset([for c in azurerm_federated_identity_credential.service : c.subject]) == toset([for s in ["copilot", "dispatch", "edge", "forecast", "gateway", "ledger", "market", "members", "pulse"] : "system:serviceaccount:ballast:${s}"])
    error_message = "Nine services, nine service accounts, one identity each."
  }
  assert {
    condition     = [for r in azurerm_role_assignment.secret : r.scope if r.principal_id == "00000000-0000-0000-0000-0000000000a1"] == ["/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/ballast/providers/Microsoft.KeyVault/vaults/ballast-test1/secrets/ledger-db"]
    error_message = "ledger must read its own database secret and no other."
  }
  assert {
    condition     = alltrue([for r in azurerm_role_assignment.secret : length(regexall("/secrets/[^/]+$", r.scope)) == 1])
    error_message = "A service may read single secrets, never the vault."
  }
  # Who can give orders to batteries.
  assert {
    condition = [for r in azurerm_role_assignment.topic : r.principal_id
      if r.role_definition_name == "Azure Event Hubs Data Sender" && endswith(r.scope, "/dispatch.commands.v1")] == ["00000000-0000-0000-0000-0000000000d1"]
    error_message = "Only dispatch may write orders."
  }
  assert {
    condition     = alltrue([for r in azurerm_role_assignment.topic : strcontains(r.scope, "/eventhubs/")])
    error_message = "Kafka rights are given on single topics, never on the namespace."
  }
  assert {
    condition     = alltrue([for s in azurerm_key_vault_secret.main : s.value == null]) && azurerm_postgresql_flexible_server.main.administrator_password == null
    error_message = "A password must never be in the plan or the state."
  }
}

run "topics" {
  command = plan

  assert {
    condition     = length(azurerm_eventhub.topic) <= 100 * azurerm_eventhub_namespace.main.capacity && sum([for t in azurerm_eventhub.topic : t.partition_count]) <= 200 * azurerm_eventhub_namespace.main.capacity
    error_message = "One processing unit carries 100 event hubs with 200 partitions in all."
  }
  assert {
    condition     = max([for t in azurerm_eventhub.topic : coalesce(t.retention_description[0].retention_time_in_hours, 0)]...) == 2160 && azurerm_eventhub_namespace.main.sku == "Premium"
    error_message = "Ninety days is the most Premium keeps, and more than Standard does."
  }
  assert {
    condition     = azurerm_eventhub.topic["ledger.postings.v1"].retention_description[0].cleanup_policy == "Compact"
    error_message = "Postings are never deleted by age."
  }
}

run "refuses_bad_values" {
  command = plan
  variables {
    subscription_id = "mine"
    suffix          = "Not-Valid"
    budget_start    = "2027-01-15T00:00:00Z"
  }
  expect_failures = [var.subscription_id, var.suffix, var.budget_start]
}
