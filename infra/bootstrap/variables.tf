variable "billing_account_id" {
  description = "Billing account ID that pays for the project, format XXXXXX-XXXXXX-XXXXXX."
  type        = string

  validation {
    condition     = can(regex("^[0-9A-Z]{6}-[0-9A-Z]{6}-[0-9A-Z]{6}$", var.billing_account_id))
    error_message = "billing_account_id must look like XXXXXX-XXXXXX-XXXXXX (uppercase letters and digits)."
  }
}

variable "project_id" {
  description = "Globally unique ID of the GCP project to create. Also prefixes the state bucket name."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must have 6 to 30 characters: lowercase letters, digits and hyphens, starting with a letter and not ending with a hyphen."
  }
}

variable "region" {
  description = "GCP region for the state bucket. Pick the region where the chosen Vertex AI model is available."
  type        = string
}

variable "budget_amount_brl" {
  description = "Monthly budget in whole Brazilian reais. Alerts fire at 50%, 90% and 100% of this value."
  type        = number
  default     = 200

  validation {
    condition     = var.budget_amount_brl > 0 && var.budget_amount_brl == floor(var.budget_amount_brl)
    error_message = "budget_amount_brl must be a positive whole number."
  }
}

variable "github_repository" {
  description = "GitHub repository allowed to authenticate from Actions, in owner/repo format."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repository))
    error_message = "github_repository must be in owner/repo format, for example octocat/hello-world."
  }
}

variable "github_repository_id" {
  description = "Numeric id of the GitHub repository (gh api repos/<owner>/<repo> --jq .id). Pins the identity to this exact repository."
  type        = string

  validation {
    condition     = can(regex("^[0-9]+$", var.github_repository_id))
    error_message = "github_repository_id must be the numeric repository id."
  }
}
