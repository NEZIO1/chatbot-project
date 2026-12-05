terraform {
  required_version = ">= 1.17"

  # Partial configuration: bucket and prefix come from backend.hcl, so no real
  # value is committed. Usage: terraform init -backend-config=backend.hcl
  backend "gcs" {}

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
