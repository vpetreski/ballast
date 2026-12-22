output "kubeconfig_command" {
  description = "Works only from inside the network: the cluster has no public endpoint."
  value       = "aws eks update-kubeconfig --region ${var.region} --name ${aws_eks_cluster.main.name}"
}

output "kafka_brokers" {
  description = "KAFKA_BROKERS of every service."
  value       = aws_msk_cluster.main.bootstrap_brokers_sasl_iam
}

output "postgres_host" {
  value = aws_db_instance.main.address
}

output "postgres_admin_secret_arn" {
  description = "Read once, by whoever makes the databases and their owners."
  value       = aws_db_instance.main.master_user_secret[0].secret_arn
}

output "secrets" {
  description = "Kubernetes Secret the chart expects → where its value lives."
  value       = { for name, s in aws_secretsmanager_secret.main : name => s.arn }
}

output "service_roles" {
  value = { for name, r in aws_iam_role.service : name => r.arn }
}
