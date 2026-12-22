# No account, no credentials, no network: the provider is a mock that knows the real schema. "plan" is the only command used here.
mock_provider "aws" {
  override_during = plan # for the types named below, invent computed values already in the plan: whole IAM policies become readable

  mock_data "aws_availability_zones" {
    defaults = { names = ["eu-west-1a", "eu-west-1b", "eu-west-1c", "eu-west-1d"] }
  }
  # The provider checks the shape of these ARNs.
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:eu-west-1:111122223333:key/data" }
  }
  mock_resource "aws_msk_cluster" {
    defaults = { arn = "arn:aws:kafka:eu-west-1:111122223333:cluster/ballast/0a1b" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::111122223333:role/mocked" }
  }
  # Everything computed here is a random word, different for each resource.
  mock_resource "aws_eks_cluster" {}
  mock_resource "aws_secretsmanager_secret" {}
}

variables {
  account_id             = "111122223333"
  cluster_admin_role_arn = "arn:aws:iam::111122223333:role/platform"
  monthly_budget_usd     = 1000
  budget_emails          = ["platform@example.com"]
}

run "plan" {
  command = plan

  assert {
    condition     = !aws_db_instance.main.publicly_accessible && aws_db_instance.main.multi_az && aws_db_instance.main.deletion_protection
    error_message = "The database must be private, have a standby and refuse to be deleted."
  }
  assert {
    condition     = aws_db_instance.main.storage_encrypted && aws_db_instance.main.kms_key_id == aws_kms_key.data.arn
    error_message = "The database must be encrypted with our own key."
  }
  assert {
    condition = alltrue([for rule in aws_vpc_security_group_ingress_rule.store :
    rule.cidr_ipv4 == null && rule.cidr_ipv6 == null && rule.referenced_security_group_id == aws_eks_cluster.main.vpc_config[0].cluster_security_group_id])
    error_message = "Only the cluster may reach Kafka and PostgreSQL."
  }
  assert {
    condition     = length(aws_subnet.private) == 3 && length(setintersection([for s in aws_subnet.private : s.cidr_block], [for s in aws_subnet.public : s.cidr_block])) == 0
    error_message = "Three private subnets in three zones, apart from the public ones."
  }
  assert {
    condition     = !aws_eks_cluster.main.vpc_config[0].endpoint_public_access && !aws_eks_cluster.main.access_config[0].bootstrap_cluster_creator_admin_permissions
    error_message = "The cluster must have no public endpoint and no administrator by accident."
  }
  assert {
    condition     = !aws_msk_cluster.main.client_authentication[0].unauthenticated && aws_msk_cluster.main.encryption_info[0].encryption_in_transit[0].client_broker == "TLS"
    error_message = "Kafka must refuse clients without an identity or without TLS."
  }
}

run "identities" {
  command = plan

  assert {
    condition     = { for a in aws_eks_pod_identity_association.service : a.service_account => a.namespace } == { for s in ["copilot", "dispatch", "edge", "forecast", "gateway", "ledger", "market", "members", "pulse"] : s => "ballast" }
    error_message = "Nine services, nine service accounts, one role each."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.secrets["ledger"].policy).Statement[0].Resource == [aws_secretsmanager_secret.main["ledger-db"].arn]
    error_message = "ledger must read its own database secret and no other."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.secrets["gateway"].policy).Statement[0].Resource == [aws_secretsmanager_secret.main["keys-gateway"].arn]
    error_message = "gateway has no database, so it may read its certificate and nothing else."
  }
  assert {
    condition = length(aws_secretsmanager_secret.main) == length(distinct(flatten([for p in aws_iam_role_policy.secrets : jsondecode(p.policy).Statement[0].Resource]))) && (
    length(aws_secretsmanager_secret.main) == length(flatten([for p in aws_iam_role_policy.secrets : jsondecode(p.policy).Statement[0].Resource])))
    error_message = "Every secret must have exactly one reader."
  }
  assert {
    condition     = !contains(keys(aws_iam_role_policy.secrets), "forecast")
    error_message = "forecast has no secret and must not be able to ask for one."
  }
  # Who can give orders to batteries, and who can move money.
  assert {
    condition = { for topic in ["dispatch.commands.v1", "ledger.postings.v1", "meter.readings.v1"] : topic => [
      for service, p in aws_iam_role_policy.kafka : service if anytrue([for s in jsondecode(p.policy).Statement :
      contains(s.Action, "kafka-cluster:WriteData") && contains(s.Resource, "arn:aws:kafka:eu-west-1:111122223333:topic/ballast/0a1b/${topic}")])
    ] } == { "dispatch.commands.v1" = ["dispatch"], "ledger.postings.v1" = ["ledger"], "meter.readings.v1" = ["gateway"] }
    error_message = "Each of these topics must have exactly one writer."
  }
  assert {
    condition     = alltrue([for v in aws_secretsmanager_secret_version.password : v.secret_string == null && v.secret_binary == null])
    error_message = "A password must never be in the plan or the state."
  }
}

run "topics" {
  command = plan

  assert {
    condition     = length(aws_msk_topic.main) == 15 && alltrue([for t in aws_msk_topic.main : t.replication_factor == 3])
    error_message = "Every topic of contracts/topics.toml, three copies each."
  }
  assert {
    condition     = jsondecode(aws_msk_topic.main["device.evidence.v1"].configs)["retention.ms"] == "7776000000"
    error_message = "Evidence decides about money and stays for ninety days."
  }
  assert {
    condition     = jsondecode(aws_msk_topic.main["ledger.postings.v1"].configs)["cleanup.policy"] == "compact"
    error_message = "Postings are never deleted by age."
  }
}

run "refuses_bad_values" {
  command = plan
  variables {
    account_id    = "1234"
    network_cidr  = "10.0.0.0/24"
    kafka_version = "3.8.x"
    budget_emails = []
  }
  expect_failures = [var.account_id, var.network_cidr, var.kafka_version, var.budget_emails]
}
