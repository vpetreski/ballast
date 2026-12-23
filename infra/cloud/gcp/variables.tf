variable "project_id" {
  description = "A project of its own: on Google Cloud the project is the boundary."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "A project id: 6 to 30 lower-case letters, digits and hyphens."
  }
}

variable "region" {
  type    = string
  default = "europe-west1"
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

variable "environment" {
  type    = string
  default = "production"
}

variable "network_cidr" {
  description = "Nodes, pods and services each take a quarter."
  type        = string
  default     = "10.40.0.0/16"
  validation {
    condition     = can(cidrhost(var.network_cidr, 0)) && try(tonumber(split("/", var.network_cidr)[1]) <= 18, false)
    error_message = "A CIDR block of /18 or larger."
  }
}

variable "cluster_admin_group" {
  description = "The Google group that runs the cluster."
  type        = string
  validation {
    condition     = can(regex("^[^@: ]+@[^@: ]+$", var.cluster_admin_group))
    error_message = "The address of the group, without a prefix."
  }
}

variable "billing_account" {
  type = string
  validation {
    condition     = can(regex("^[0-9A-F]{6}(-[0-9A-F]{6}){2}$", var.billing_account))
    error_message = "A billing account id, as in 000000-AAAAAA-000000."
  }
}

variable "monthly_budget" {
  description = "In the currency of the billing account. Its billing administrators get the warnings."
  type        = number
  validation {
    condition     = var.monthly_budget > 0 && floor(var.monthly_budget) == var.monthly_budget
    error_message = "A whole number above zero."
  }
}
