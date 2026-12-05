output "project_id" {
  description = "ID of the created GCP project."
  value       = google_project.main.project_id
}

output "tfstate_bucket" {
  description = "Name of the Cloud Storage bucket that holds the Terraform remote state."
  value       = google_storage_bucket.tfstate.name
}

output "workload_identity_provider" {
  description = "Full resource name of the Workload Identity provider, for the GitHub Actions auth step."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "planner_service_account" {
  description = "Email of the read-only service account used by CI on pull requests."
  value       = google_service_account.planner.email
}

output "deployer_service_account" {
  description = "Email of the service account used by CI to apply on the master branch."
  value       = google_service_account.deployer.email
}
