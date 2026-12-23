variable "subscription_id" {
  description = "The only subscription this may ever touch."
  type        = string
  validation {
    condition     = can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.subscription_id))
    error_message = "A subscription id is a lower-case UUID."
  }
}

variable "tenant_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", var.tenant_id))
    error_message = "A tenant id is a lower-case UUID."
  }
}

variable "location" {
  description = "A region with three availability zones."
  type        = string
  default     = "northeurope"
}

variable "name" {
  description = "Prefix of every resource."
  type        = string
  default     = "ballast"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,11}$", var.name))
    error_message = "Lower-case letters, digits and hyphens, 2 to 12 characters, starting with a letter."
  }
}

variable "suffix" {
  description = "Key Vault, Event Hubs and PostgreSQL share one namespace with every other customer of Azure."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9]{3,8}$", var.suffix))
    error_message = "Three to eight lower-case letters or digits."
  }
}

variable "environment" {
  type    = string
  default = "production"
}

variable "network_cidr" {
  type    = string
  default = "10.30.0.0/16"
  validation {
    condition     = can(cidrhost(var.network_cidr, 0)) && try(tonumber(split("/", var.network_cidr)[1]) <= 20, false)
    error_message = "A CIDR block of /20 or larger."
  }
}

variable "kubernetes_version" {
  type    = string
  default = "1.37"
}

variable "cluster_admin_group_id" {
  description = "Object id of the Entra group that runs the cluster. Local accounts are switched off."
  type        = string
}

variable "monthly_budget" {
  description = "In the currency of the subscription."
  type        = number
  validation {
    condition     = var.monthly_budget > 0
    error_message = "A budget of nothing warns about everything."
  }
}

variable "budget_start" {
  description = "First day of the month in which the budget begins."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{4}-[0-9]{2}-01T00:00:00Z$", var.budget_start))
    error_message = "Azure accepts only the first of a month, as in 2027-01-01T00:00:00Z."
  }
}

variable "budget_emails" {
  type = list(string)
  validation {
    condition     = length(var.budget_emails) > 0
    error_message = "A budget that tells nobody is no alarm."
  }
}
