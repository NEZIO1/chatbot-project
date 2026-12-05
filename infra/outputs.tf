output "sql_connection_name" {
  description = "Cloud SQL connection name (project:region:instance), used by the Cloud Run connector."
  value       = google_sql_database_instance.main.connection_name
}

output "registry_url" {
  description = "Docker repository URL. Image tags are appended to it (<registry_url>/api:<tag>)."
  value       = "${google_artifact_registry_repository.chatbot.location}-docker.pkg.dev/${google_artifact_registry_repository.chatbot.project}/${google_artifact_registry_repository.chatbot.repository_id}"
}

output "backend_service_account_email" {
  description = "Email of the backend service account (api service, migrate and ingest jobs)."
  value       = google_service_account.backend.email
}

output "web_service_account_email" {
  description = "Email of the web service account (Next.js BFF)."
  value       = google_service_account.web.email
}
