# One IAM role per service. EKS Pod Identity hands it to the pod for a few hours at a time; no key exists that could leak.
locals {
  topics        = jsondecode(file("${path.module}/../topics.json"))
  services      = toset(flatten([for t in local.topics : concat([t.writer], t.readers)]))
  writes        = { for s in local.services : s => [for name, t in local.topics : name if t.writer == s] }
  reads         = { for s in local.services : s => [for name, t in local.topics : name if contains(t.readers, s) || t.writer == s] }
  transactional = toset(["forecast"]) # publishes a forecast for all districts or none

  # Every secret has exactly one reader. The names are those of the Kubernetes Secrets the chart expects.
  secrets = merge(
    { for s in local.databases : "${s}-db" => s },
    { copilot-operator = "copilot", keys-dispatch = "dispatch", keys-gateway = "gateway", keys-edge = "edge" },
  )
  passwords = toset([for name in keys(local.secrets) : name if !startswith(name, "keys-")])

  # arn:...:cluster/<name>/<uuid> → arn:...:topic/<name>/<uuid>/<topic>
  kafka = { for kind in ["topic", "group", "transactional-id"] : kind => replace(aws_msk_cluster.main.arn, ":cluster/", ":${kind}/") }
}

resource "aws_iam_role" "service" {
  for_each = local.services
  name     = "${var.name}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Principal = { Service = "pods.eks.amazonaws.com" }
      Condition = {
        StringEquals = { "aws:SourceAccount" = var.account_id }
        ArnEquals    = { "aws:SourceArn" = aws_eks_cluster.main.arn }
      }
    }]
  })
}

resource "aws_eks_pod_identity_association" "service" {
  for_each        = local.services
  cluster_name    = aws_eks_cluster.main.name
  namespace       = "ballast"
  service_account = each.key
  role_arn        = aws_iam_role.service[each.key].arn
}

resource "aws_iam_role_policy" "kafka" {
  for_each = local.services
  name     = "kafka"
  role     = aws_iam_role.service[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [for s in [
      {
        Action   = ["kafka-cluster:Connect", "kafka-cluster:DescribeCluster", "kafka-cluster:WriteDataIdempotently"]
        Resource = [aws_msk_cluster.main.arn]
      },
      {
        Action   = ["kafka-cluster:DescribeTopic", "kafka-cluster:ReadData"]
        Resource = [for t in local.reads[each.key] : "${local.kafka["topic"]}/${t}"]
      },
      {
        Action   = ["kafka-cluster:DescribeTopic", "kafka-cluster:WriteData"]
        Resource = [for t in local.writes[each.key] : "${local.kafka["topic"]}/${t}"]
      },
      {
        Action   = ["kafka-cluster:DescribeGroup", "kafka-cluster:AlterGroup"]
        Resource = ["${local.kafka["group"]}/${each.key}"]
      },
      {
        Action   = ["kafka-cluster:DescribeTransactionalId", "kafka-cluster:AlterTransactionalId"]
        Resource = contains(local.transactional, each.key) ? ["${local.kafka["transactional-id"]}/${each.key}"] : []
      },
    ] : merge({ Effect = "Allow" }, s) if length(s.Resource) > 0]
  })
}

resource "aws_secretsmanager_secret" "main" {
  for_each   = local.secrets
  name       = "${var.name}/${each.key}"
  kms_key_id = aws_kms_key.data.arn
}

# Made during the run and written straight into the secret: neither the plan nor the state ever holds a password.
# The keys-* secrets stay empty here. Whoever makes the signing key and the certificates puts them in.
ephemeral "random_password" "main" {
  for_each = local.passwords
  length   = 40
  special  = false
}

resource "aws_secretsmanager_secret_version" "password" {
  for_each                 = local.passwords
  secret_id                = aws_secretsmanager_secret.main[each.key].id
  secret_string_wo         = ephemeral.random_password.main[each.key].result
  secret_string_wo_version = 1 # raise it to change the passwords
}

resource "aws_iam_role_policy" "secrets" {
  for_each = toset(values(local.secrets))
  name     = "secrets"
  role     = aws_iam_role.service[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
        Resource = [for name, owner in local.secrets : aws_secretsmanager_secret.main[name].arn if owner == each.key]
      },
      {
        Effect    = "Allow"
        Action    = ["kms:Decrypt"]
        Resource  = [aws_kms_key.data.arn]
        Condition = { StringEquals = { "kms:EncryptionContext:SecretARN" = [for name, owner in local.secrets : aws_secretsmanager_secret.main[name].arn if owner == each.key] } }
      },
    ]
  })
}
