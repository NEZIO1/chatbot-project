# The backend service account is the identity Cloud Scheduler uses below. It may start
# the ingest job and nothing else: run.invoker is granted on this one job, never on
# the project, so it cannot run the migrate job or call other Cloud Run resources.
resource "google_cloud_run_v2_job_iam_member" "ingest_invoker" {
  project  = google_cloud_run_v2_job.jobs["ingest"].project
  location = google_cloud_run_v2_job.jobs["ingest"].location
  name     = google_cloud_run_v2_job.jobs["ingest"].name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.backend.email}"
}

# Daily trigger of the ingest job. Scheduler calls the Cloud Run Admin API directly
# (`jobs/<name>:run`), so no extra service sits between the clock and the job.
resource "google_cloud_scheduler_job" "ingest_daily" {
  name        = "ingest-daily"
  region      = var.region
  description = "Runs the Cloud Run job ingest every day at 07:00 (Sao Paulo)."

  # 07:00 in America/Sao_Paulo, so new diaries published early in the morning are
  # picked up the same day. The time zone is explicit: the cron is not in UTC.
  schedule  = "0 7 * * *"
  time_zone = "America/Sao_Paulo"

  # Paused on 2026-12-06: the project is a portfolio demo, and the owner wants the Gemini API
  # spent only on chat questions. Every run extracts licitacoes and embeds new chunks, which
  # costs tokens. The data loaded up to 2026-12-04 stays. Set to false to resume daily loads.
  paused = true

  # The Admin API answers right away with a long-running operation, so the call
  # itself is short even though the job runs for up to an hour.
  attempt_deadline = "180s"

  retry_config {
    # Retries only the HTTP call to the Admin API (for example a 5xx), not the job.
    retry_count = 1
  }

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.jobs["ingest"].name}:run"

    # Google APIs (run.googleapis.com) need an OAuth access token. An OIDC token
    # is for calling Cloud Run services and Cloud Functions, not this API.
    oauth_token {
      service_account_email = google_service_account.backend.email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [
    google_project_service.apis,
    google_cloud_run_v2_job_iam_member.ingest_invoker,
  ]
}
