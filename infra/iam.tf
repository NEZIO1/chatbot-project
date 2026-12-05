# account_id must have 6 to 30 characters, so "web" alone is not valid.
resource "google_service_account" "backend" {
  account_id   = "chatbot-backend"
  display_name = "Chatbot backend (api service and jobs)"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "web" {
  account_id   = "chatbot-web"
  display_name = "Chatbot web (Next.js BFF)"

  depends_on = [google_project_service.apis]
}

# Project-level roles for the backend. Least privilege: only what the api and
# the jobs call (Cloud SQL connector and Vertex AI).
resource "google_project_iam_member" "backend_cloudsql_client" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = "serviceAccount:${google_service_account.backend.email}"
}

resource "google_project_iam_member" "backend_aiplatform_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.backend.email}"
}

# Secret access is granted on each secret, never on the project, so a leaked
# service account cannot read secrets it does not use.
resource "google_secret_manager_secret_iam_member" "backend_database_url" {
  secret_id = google_secret_manager_secret.database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.backend.email}"
}

resource "google_secret_manager_secret_iam_member" "web_api_key_web" {
  secret_id = google_secret_manager_secret.api_key_web.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.web.email}"
}

# terraform plan refreshes the database-url secret version, which reads its value.
# The planner can already read that value from the state, so this adds no new exposure.
resource "google_secret_manager_secret_iam_member" "planner_database_url" {
  secret_id = google_secret_manager_secret.database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${var.github_planner_service_account}"
}
