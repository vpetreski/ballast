# One managed identity per service. AKS signs a token for the service account, Entra trusts it; no key exists that could leak.
locals {
  topics   = jsondecode(file("${path.module}/../topics.json"))
  services = toset(flatten([for t in local.topics : concat([t.writer], t.readers)]))

  # A writer may read its own topic: that is where forecast finds what it said before.
  topic_roles = merge([for name, t in local.topics : merge(
    { "${t.writer} writes ${name}" = { service = t.writer, topic = name, role = "Azure Event Hubs Data Sender" } },
    { for s in concat([t.writer], t.readers) : "${s} reads ${name}" => { service = s, topic = name, role = "Azure Event Hubs Data Receiver" } },
  )]...)

  # Every secret has exactly one reader. The names are those of the Kubernetes Secrets the chart expects.
  secrets = merge(
    { for s in local.databases : "${s}-db" => s },
    { copilot-operator = "copilot", keys-dispatch = "dispatch", keys-gateway = "gateway", keys-edge = "edge" },
  )
  passwords = toset([for name in keys(local.secrets) : name if !startswith(name, "keys-")])
}

resource "azurerm_user_assigned_identity" "service" {
  for_each            = local.services
  name                = "${var.name}-${each.key}"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "service" {
  for_each                  = local.services
  name                      = "kubernetes"
  user_assigned_identity_id = azurerm_user_assigned_identity.service[each.key].id
  issuer                    = azurerm_kubernetes_cluster.main.oidc_issuer_url
  subject                   = "system:serviceaccount:ballast:${each.key}"
  audience                  = ["api://AzureADTokenExchange"]
}

resource "azurerm_role_assignment" "topic" {
  for_each             = local.topic_roles
  scope                = azurerm_eventhub.topic[each.value.topic].id
  role_definition_name = each.value.role
  principal_id         = azurerm_user_assigned_identity.service[each.value.service].principal_id
  principal_type       = "ServicePrincipal"
}

# Made during the run and written straight to where they are used: neither the plan nor the state ever holds a password.
ephemeral "random_password" "main" {
  for_each    = setunion(local.passwords, ["admin-db"])
  length      = 40
  special     = false
  min_upper   = 1
  min_lower   = 1
  min_numeric = 1
}

# The keys-* secrets start as the word "unset". Whoever makes the signing key and the certificates replaces it, and
# Terraform does not notice: it never reads what is in a secret.
resource "azurerm_key_vault_secret" "main" {
  for_each         = setunion(keys(local.secrets), ["admin-db"])
  name             = each.key
  key_vault_id     = azurerm_key_vault.main.id
  value_wo         = startswith(each.key, "keys-") ? "unset" : ephemeral.random_password.main[each.key].result
  value_wo_version = 1 # raise it to change the passwords
  tags             = local.tags
  depends_on       = [azurerm_role_assignment.terraform, azurerm_private_endpoint.main]
}

# Read access is given on one secret at a time, never on the vault.
resource "azurerm_role_assignment" "secret" {
  for_each             = local.secrets
  scope                = azurerm_key_vault_secret.main[each.key].resource_versionless_id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.service[each.value].principal_id
  principal_type       = "ServicePrincipal"
}
