terraform {
  required_version = ">= 1.17"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.0"
    }
  }
}

# Default provider: project, API enablement and the state bucket.
# No user_project_override here: the project does not exist yet when it is created.
provider "google" {
  region = var.region
}

# The Billing Budget API rejects user credentials unless the call is billed to a
# project that has the API enabled. This alias sends the quota project header and
# is used only by the budget resource.
provider "google" {
  alias                 = "billing"
  region                = var.region
  user_project_override = true
  billing_project       = var.project_id
}
