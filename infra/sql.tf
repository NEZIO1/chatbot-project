# Alphanumeric only: the password goes inside a connection URL (secrets.tf),
# where characters like "@" or "/" would need percent-encoding.
resource "random_password" "db" {
  length  = 32
  special = false
}

resource "google_sql_database_instance" "main" {
  name             = "chatbot"
  region           = var.region
  database_version = "POSTGRES_16"

  # The only fixed cost of the project, and it holds the ingested data:
  # destroying it requires turning this and the settings flag below off in a
  # separate, deliberate apply.
  deletion_protection = true

  settings {
    edition = "ENTERPRISE"
    tier    = var.sql_tier

    # Second layer: protection enforced by the Cloud SQL API itself, so the
    # instance also survives a delete from the console or gcloud.
    deletion_protection_enabled = true

    availability_type = "ZONAL"
    disk_type         = "PD_SSD"
    disk_size         = 10
    # Fixed size keeps the cost predictable under the limited credit.
    disk_autoresize = false

    backup_configuration {
      enabled    = true
      start_time = "05:00" # UTC, 02:00 in America/Sao_Paulo

      backup_retention_settings {
        retained_backups = 7
        retention_unit   = "COUNT"
      }
    }

    # Public IPv4 with no authorized networks: nothing can reach the instance
    # directly. Access is only through the Cloud Run connector (IAM-checked).
    ip_configuration {
      ipv4_enabled = true
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_sql_database" "chatbot" {
  name     = "chatbot"
  instance = google_sql_database_instance.main.name
}

resource "google_sql_user" "chatbot" {
  name     = "chatbot"
  instance = google_sql_database_instance.main.name
  password = random_password.db.result
}
