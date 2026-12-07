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

# Service account of the database VM. It has no project-level role: only what the
# VM does at runtime (read one secret, write backup files, pull one image), each
# granted on that single resource below.
resource "google_service_account" "db" {
  account_id   = "chatbot-db"
  display_name = "Chatbot database VM"

  depends_on = [google_project_service.apis]
}

# Project-level role for the backend. Least privilege: the api and the jobs call
# Vertex AI. It is the fallback path: while the billing account is a free trial the backend
# uses the Gemini API key below instead. The database needs no IAM: the backend reaches it
# over the private VPC with the password from database-url.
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

# The api service and the ingest job (both run as this account) call the models with it.
resource "google_secret_manager_secret_iam_member" "backend_gemini_api_key" {
  secret_id = google_secret_manager_secret.gemini_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.backend.email}"
}

resource "google_secret_manager_secret_iam_member" "web_api_key_web" {
  secret_id = google_secret_manager_secret.api_key_web.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.web.email}"
}

# The two secrets of the site login (spec, section 4, "Acesso ao site"), read by the web
# service only.
resource "google_secret_manager_secret_iam_member" "web_auth_secret" {
  secret_id = google_secret_manager_secret.auth_secret.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.web.email}"
}

resource "google_secret_manager_secret_iam_member" "web_google_oauth_client_secret" {
  secret_id = google_secret_manager_secret.google_oauth_client_secret.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.web.email}"
}

# The database VM reads the password at boot with its own metadata-server token, so the
# password never sits in instance metadata (which the planner, a viewer, can read).
resource "google_secret_manager_secret_iam_member" "db_db_password" {
  secret_id = google_secret_manager_secret.db_password.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.db.email}"
}

# objectCreator can add objects but cannot overwrite, read or delete them. A
# compromised VM therefore cannot destroy the backups it uploads; the 14 day lifecycle
# rule (backups.tf) is the only thing that deletes them.
resource "google_storage_bucket_iam_member" "db_backups_creator" {
  bucket = google_storage_bucket.db_backups.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.db.email}"
}

# terraform plan refreshes the secret versions below, which reads their values.
# The planner can already read those values from the state, so this adds no new exposure.
resource "google_secret_manager_secret_iam_member" "planner_database_url" {
  secret_id = google_secret_manager_secret.database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${var.github_planner_service_account}"
}

resource "google_secret_manager_secret_iam_member" "planner_db_password" {
  secret_id = google_secret_manager_secret.db_password.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${var.github_planner_service_account}"
}
