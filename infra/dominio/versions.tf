terraform {
  required_version = ">= 1.17"

  # Local state on purpose: this layer is applied only by the domain owner, from
  # their own machine. The state file (terraform.tfstate) is ignored by git.

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.0"
    }
    # 0.x provider: ~> 0.1.23 allows 0.1.x from 0.1.23 on, never 0.2.0. Releases
    # before 0.1.20 sent overwrite=true on create, which replaces whole record
    # sets (including MX and SPF), so the floor matters.
    hostinger = {
      source  = "hostinger/hostinger"
      version = "~> 0.1.23"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# No arguments on purpose: the provider reads the API token from the
# HOSTINGER_API_TOKEN environment variable, so it never lands in a file or in
# the state's configuration.
provider "hostinger" {}
