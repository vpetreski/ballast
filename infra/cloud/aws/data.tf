locals {
  # In Auto Mode the nodes and the control plane share this group, so "the cluster" is one source.
  cluster_group = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  stores        = { kafka = 9098, postgres = 5432 } # 9098: TLS with IAM
  databases     = toset(["copilot", "dispatch", "ledger", "market", "members", "pulse"])
}

# Reachable from the cluster on one port, from nowhere else. No egress rule: a store answers, it does not call.
resource "aws_security_group" "store" {
  for_each    = local.stores
  name        = "${var.name}-${each.key}"
  description = "${each.key}: from the cluster only"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "store" {
  for_each                     = local.stores
  security_group_id            = aws_security_group.store[each.key].id
  referenced_security_group_id = local.cluster_group
  ip_protocol                  = "tcp"
  from_port                    = each.value
  to_port                      = each.value
}

# Express brokers keep three copies in three zones and leave neither storage nor minimum in-sync replicas to us.
resource "aws_msk_cluster" "main" {
  cluster_name           = var.name
  kafka_version          = var.kafka_version
  number_of_broker_nodes = 3

  broker_node_group_info {
    instance_type   = "express.m7g.large"
    client_subnets  = [for s in aws_subnet.private : s.id]
    security_groups = [aws_security_group.store["kafka"].id]
  }

  client_authentication {
    unauthenticated = false
    sasl { iam = true }
  }

  encryption_info {
    encryption_at_rest_kms_key_arn = aws_kms_key.data.arn
    encryption_in_transit {
      client_broker = "TLS"
      in_cluster    = true
    }
  }

  logging_info {
    broker_logs {
      cloudwatch_logs {
        enabled   = true
        log_group = aws_cloudwatch_log_group.main["kafka"].name
      }
    }
  }
}

resource "aws_msk_topic" "main" {
  for_each           = local.topics
  cluster_arn        = aws_msk_cluster.main.arn
  name               = each.key
  partition_count    = each.value.partitions
  replication_factor = 3
  configs = jsonencode(merge(
    { "compression.type" = "gzip" },
    each.value.retention_hours == null
    ? { "cleanup.policy" = "compact" }
    : { "cleanup.policy" = "delete", "retention.ms" = tostring(each.value.retention_hours * 3600000) }
  ))
}

resource "aws_db_subnet_group" "main" {
  name       = var.name
  subnet_ids = [for s in aws_subnet.private : s.id]
}

resource "aws_db_parameter_group" "main" {
  name_prefix = "${var.name}-"
  family      = "postgres18"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  lifecycle { create_before_destroy = true }
}

# One instance with a standby in another zone. The six databases and their owners inside it are not Terraform's to make:
# the AWS provider has no such resource. See "A database per service" in ../README.md.
resource "aws_db_instance" "main" {
  identifier            = var.name
  engine                = "postgres"
  engine_version        = "18"
  instance_class        = "db.m7g.large"
  multi_az              = true
  storage_type          = "gp3"
  allocated_storage     = 100
  max_allocated_storage = 500
  storage_encrypted     = true
  kms_key_id            = aws_kms_key.data.arn

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.store["postgres"].id]
  parameter_group_name   = aws_db_parameter_group.main.name
  publicly_accessible    = false

  username                      = "ballast_admin"
  manage_master_user_password   = true # RDS makes it, keeps it in Secrets Manager and changes it
  master_user_secret_kms_key_id = aws_kms_key.data.arn

  backup_retention_period         = 14
  copy_tags_to_snapshot           = true
  deletion_protection             = true
  skip_final_snapshot             = false
  final_snapshot_identifier       = "${var.name}-final"
  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  depends_on = [aws_cloudwatch_log_group.main]
}
