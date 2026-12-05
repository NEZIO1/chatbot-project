# Alphanumeric only: the password goes inside a connection URL (database-url below),
# where characters like "@" or "/" would need percent-encoding. 32 characters from a
# 62-symbol alphabet is about 190 bits.
resource "random_password" "db" {
  length  = 32
  special = false
}

# The password has its own secret because the database VM reads it at boot (db.tf).
# The VM can read this secret only, never database-url, which is built from it.
# Rotation: see infra/DB.md. The role password inside Postgres is set only when the
# data directory is first created, so changing this secret alone breaks the login.
resource "google_secret_manager_secret" "db_password" {
  secret_id = local.db_password_secret_id

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "db_password" {
  secret      = google_secret_manager_secret.db_password.id
  secret_data = random_password.db.result
}

resource "google_secret_manager_secret" "database_url" {
  secret_id = "database-url"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

# Format read by backend/app/config.py (DATABASE_URL): SQLAlchemy + psycopg 3 over the
# private VPC. The host is the reserved internal address of the database VM (db.tf),
# which does not change when the VM is recreated.
# The password is alphanumeric (see above), so it needs no URL encoding.
resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.database_url.id
  secret_data = "postgresql+psycopg://${local.db_user}:${random_password.db.result}@${google_compute_address.db_internal.address}:5432/${local.db_name}"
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
