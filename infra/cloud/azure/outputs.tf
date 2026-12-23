output "kubeconfig_command" {
  description = "Works only from inside the network: the cluster has no public endpoint."
  value       = "az aks get-credentials --resource-group ${azurerm_resource_group.main.name} --name ${azurerm_kubernetes_cluster.main.name}"
}

output "kafka_brokers" {
  description = "KAFKA_BROKERS of every service."
  value       = "${azurerm_eventhub_namespace.main.name}.servicebus.windows.net:9093"
}

output "postgres_host" {
  value = azurerm_postgresql_flexible_server.main.fqdn
}

output "postgres_admin_secret" {
  description = "Read once, by whoever makes the databases and their owners."
  value       = "${azurerm_key_vault.main.vault_uri}secrets/admin-db"
}

output "secrets" {
  description = "Kubernetes Secret the chart expects → where its value lives."
  value       = { for name in keys(local.secrets) : name => "${azurerm_key_vault.main.vault_uri}secrets/${name}" }
}

output "service_identities" {
  description = "Client ids, for the annotation azure.workload.identity/client-id on each service account."
  value       = { for name, i in azurerm_user_assigned_identity.service : name => i.client_id }
}
