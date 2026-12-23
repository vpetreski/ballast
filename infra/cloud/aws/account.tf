# One key for everything at rest. Its use is still separated: a service may decrypt only its own secret (identity.tf).
resource "aws_kms_key" "data" {
  description             = "${var.name}: cluster secrets, Kafka, PostgreSQL, Secrets Manager, logs"
  enable_key_rotation     = true
  deletion_window_in_days = 30

  # The first statement is the default one: who in this account may use the key is decided by IAM. CloudWatch Logs has no role
  # of ours and has to be named here.
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${var.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Effect    = "Allow"
        Principal = { Service = "logs.${var.region}.amazonaws.com" }
        Action    = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"]
        Resource  = "*"
        Condition = { ArnLike = { "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${var.region}:${var.account_id}:log-group:*" } }
      },
    ]
  })
}

# EKS and RDS would make their log groups themselves, without our key and without an end.
resource "aws_cloudwatch_log_group" "main" {
  for_each = {
    kafka             = "/${var.name}/kafka"
    kubernetes        = "/aws/eks/${var.name}/cluster"
    postgres          = "/aws/rds/instance/${var.name}/postgresql"
    postgres_upgrades = "/aws/rds/instance/${var.name}/upgrade"
  }
  name              = each.value
  kms_key_id        = aws_kms_key.data.arn
  retention_in_days = 30
}

resource "aws_kms_alias" "data" {
  name          = "alias/${var.name}-data"
  target_key_id = aws_kms_key.data.key_id
}

# It warns, it stops nothing. The filter needs "project" activated once as a cost allocation tag in the billing console.
resource "aws_budgets_budget" "monthly" {
  name         = var.name
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = [format("user:project$%s", var.name)]
  }

  dynamic "notification" {
    for_each = { ACTUAL = 80, FORECASTED = 100 }
    content {
      notification_type          = notification.key
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      comparison_operator        = "GREATER_THAN"
      subscriber_email_addresses = var.budget_emails
    }
  }
}
