output "db_internal_ip" {
  description = "Fixed internal IP of the database VM, the host in the database-url secret. Reachable only from the chatbot subnet and through IAP tunnels."
  value       = google_compute_address.db_internal.address
}

output "db_instance_name" {
  description = "Name of the database VM. Used by gcloud compute ssh and start-iap-tunnel (infra/DB.md)."
  value       = google_compute_instance.db.name
}

output "db_zone" {
  description = "Zone of the database VM. gcloud needs it for ssh and start-iap-tunnel."
  value       = google_compute_instance.db.zone
}

output "db_backup_bucket" {
  description = "Cloud Storage bucket that receives the daily pg_dump files (14 days of retention)."
  value       = google_storage_bucket.db_backups.name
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

output "api_service_url" {
  description = "Public URL of the Cloud Run api service. The pipeline calls GET /health on it as the smoke test."
  value       = google_cloud_run_v2_service.api.uri
}

output "api_service_name" {
  description = "Name of the Cloud Run api service."
  value       = google_cloud_run_v2_service.api.name
}

output "migrate_job_name" {
  description = "Name of the Cloud Run job that runs `alembic upgrade head`. The pipeline executes it after every apply."
  value       = google_cloud_run_v2_job.jobs["migrate"].name
}

output "ingest_job_name" {
  description = "Name of the Cloud Run job that runs the daily ingestion (triggered by Cloud Scheduler)."
  value       = google_cloud_run_v2_job.jobs["ingest"].name
}

output "web_service_url" {
  description = "run.app URL of the web service (the site), usable before the custom domain exists."
  value       = google_cloud_run_v2_service.web.uri
}
