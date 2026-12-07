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

# The key of the Gemini Developer API (Google AI Studio, prepaid), read by the backend as
# GEMINI_API_KEY. The project is on a free-trial billing account, which cannot pay for Vertex AI
# generative calls, so the api and the ingest job use this API instead (spec, section 8).
# Like api-key-web, it has no secret_version here: the value never passes through Terraform. It
# is added by hand, `gcloud secrets versions add gemini-api-key --data-file=-`. The secret
# already exists (it was created before this resource), so the import block adopts it on the
# first apply instead of failing with "already exists". The block can be removed afterwards.
import {
  to = google_secret_manager_secret.gemini_api_key
  id = "projects/${var.project_id}/secrets/gemini-api-key"
}

resource "google_secret_manager_secret" "gemini_api_key" {
  secret_id = "gemini-api-key"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

# Signs and encrypts the site's session cookie (Auth.js reads it as AUTH_SECRET). Generated here,
# like the database password: nobody needs to know it, and a new value only logs everyone out.
# 48 alphanumeric characters is about 285 bits.
resource "random_password" "auth_secret" {
  length  = 48
  special = false
}

resource "google_secret_manager_secret" "auth_secret" {
  secret_id = "auth-secret"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "auth_secret" {
  secret      = google_secret_manager_secret.auth_secret.id
  secret_data = random_password.auth_secret.result
}

# The secret of the Google OAuth client of the site login (AUTH_GOOGLE_SECRET). The client is
# created by hand in the console (Google Auth Platform has no Terraform resource), so its secret
# never passes through Terraform either: same pattern as gemini-api-key. The secret is created
# with its value before this resource exists, and the import block adopts it.
import {
  to = google_secret_manager_secret.google_oauth_client_secret
  id = "projects/${var.project_id}/secrets/google-oauth-client-secret"
}

resource "google_secret_manager_secret" "google_oauth_client_secret" {
  secret_id = "google-oauth-client-secret"

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}
