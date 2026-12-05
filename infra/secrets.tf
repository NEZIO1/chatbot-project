resource "google_secret_manager_secret" "database_url" {
  secret_id = "database-url"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

# Format read by backend/app/config.py (DATABASE_URL): SQLAlchemy + psycopg 3
# over the Cloud SQL unix socket mounted by the Cloud Run connector.
# The password is alphanumeric (see sql.tf), so it needs no URL encoding.
resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.database_url.id
  secret_data = "postgresql+psycopg://${google_sql_user.chatbot.name}:${random_password.db.result}@/${google_sql_database.chatbot.name}?host=/cloudsql/${google_sql_database_instance.main.connection_name}"
}

# Created empty on purpose: API keys never pass through Terraform. The value is
# added later, from the output of `chatbot criar-chave --nome web`.
resource "google_secret_manager_secret" "api_key_web" {
  secret_id = "api-key-web"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}
