output "kubeconfig_command" {
  description = "Works only from inside the network: the cluster has no public endpoint."
  value       = "gcloud container clusters get-credentials ${google_container_cluster.main.name} --region ${var.region} --project ${var.project_id} --internal-ip"
}

output "kafka_brokers" {
  description = "KAFKA_BROKERS of every service."
  value       = "bootstrap.${google_managed_kafka_cluster.main.cluster_id}.${var.region}.managedkafka.${var.project_id}.cloud.goog:9092"
}

output "postgres_host" {
  value = google_sql_database_instance.main.private_ip_address
}

output "secrets" {
  description = "Kubernetes Secret the chart expects → where its value lives."
  value       = { for name, s in google_secret_manager_secret.main : name => s.id }
}

output "service_accounts" {
  description = "For the annotation iam.gke.io/gcp-service-account on each service account."
  value       = { for name, a in google_service_account.service : name => a.email }
}
