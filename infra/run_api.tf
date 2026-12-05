# Cloud Run service "api": FastAPI + agent. The name is part of the contract with
# the deploy pipeline (api_service_name output), so do not rename it.
resource "google_cloud_run_v2_service" "api" {
  name     = "api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  # The service is stateless and rebuilt on every merge; the data lives in Cloud SQL,
  # which has its own protection. With the provider default (true), any destroy or
  # recreate of the service would be blocked for no benefit.
  deletion_protection = false

  template {
    service_account = google_service_account.backend.email

    scaling {
      min_instance_count = 0 # scale to zero: no idle cost
      max_instance_count = 2 # also caps the number of database connections
    }

    # Native Cloud SQL connector: Cloud Run mounts the instance's unix socket under
    # /cloudsql/<connection_name>, so no VPC and no public database access are needed.
    # It matches the host=/cloudsql/... part of the database-url secret.
    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.main.connection_name]
      }
    }

    containers {
      image = var.api_image

      ports {
        container_port = 8080
      }

      env {
        name = "DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.database_url.secret_id
            version = "latest"
          }
        }
      }

      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        # CPU is only billed while a request is being served.
        cpu_idle = true
        # Extra CPU during startup shortens the cold start after scaling to zero.
        startup_cpu_boost = true
      }
    }
  }

  # A revision is rejected if the secret version does not exist yet or if the service
  # account cannot read it, so those must be applied first.
  depends_on = [
    google_project_service.apis,
    google_project_iam_member.backend_cloudsql_client,
    google_secret_manager_secret_iam_member.backend_database_url,
    google_secret_manager_secret_version.database_url,
  ]
}

# Public on purpose: the browser never calls the api (the Next.js BFF does), but
# Postman and the evals must. Access control is the application-level API key
# (spec, section 4), not Cloud Run IAM.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  project  = google_cloud_run_v2_service.api.project
  location = google_cloud_run_v2_service.api.location
  name     = google_cloud_run_v2_service.api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}
