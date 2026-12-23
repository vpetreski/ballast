variable "account_id" {
  description = "The only account this may ever touch."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "An AWS account id has twelve digits."
  }
}

variable "region" {
  type    = string
  default = "eu-west-1"
}

variable "name" {
  description = "Prefix of every resource."
  type        = string
  default     = "ballast"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,19}$", var.name))
    error_message = "Lower-case letters, digits and hyphens, 2 to 20 characters, starting with a letter."
  }
}

variable "environment" {
  type    = string
  default = "production"
}

variable "network_cidr" {
  type    = string
  default = "10.20.0.0/16"
  validation {
    condition     = can(cidrhost(var.network_cidr, 0)) && try(tonumber(split("/", var.network_cidr)[1]) <= 18, false)
    error_message = "A CIDR block of /18 or larger: every pod takes an address of the network."
  }
}

variable "kubernetes_version" {
  type    = string
  default = "1.37"
}

variable "kafka_version" {
  description = "As MSK writes it. 3.9.x is the version AWS recommends."
  type        = string
  default     = "3.9.x.kraft"
  validation {
    condition     = endswith(var.kafka_version, ".kraft")
    error_message = "Express brokers in KRaft mode only: 3.9.x.kraft or newer."
  }
}

variable "cluster_admin_role_arn" {
  description = "The IAM role of the people who run the cluster. Nobody else gets in, not even the identity that created it."
  type        = string
  validation {
    condition     = can(regex("^arn:aws[a-z-]*:iam::[0-9]{12}:role/", var.cluster_admin_role_arn))
    error_message = "The ARN of an IAM role."
  }
}

variable "monthly_budget_usd" {
  type = number
  validation {
    condition     = var.monthly_budget_usd > 0
    error_message = "A budget of nothing warns about everything."
  }
}

variable "budget_emails" {
  type = list(string)
  validation {
    condition     = length(var.budget_emails) > 0
    error_message = "A budget that tells nobody is no alarm."
  }
}
