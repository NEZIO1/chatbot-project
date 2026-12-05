output "project_id" {
  description = "ID of the created GCP project."
  value       = google_project.main.project_id
}

output "tfstate_bucket" {
  description = "Name of the Cloud Storage bucket that holds the Terraform remote state."
  value       = google_storage_bucket.tfstate.name
}
