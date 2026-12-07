# Cloud Run service "web": the Next.js site and its BFF (task I4). The browser only talks to
# this service; the BFF calls the api with the key of the `web` client, which never leaves
# the server (frontend/CLAUDE.md, "Segurança").
resource "google_cloud_run_v2_service" "web" {
  name     = "web"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  # Stateless and rebuilt on every merge, like the api service.
  deletion_protection = false

  template {
    service_account = google_service_account.web.email

    scaling {
      min_instance_count = 0 # scale to zero: no idle cost
      max_instance_count = 2
    }

    # No VPC access: the web service only calls the api over its public URL.

    containers {
      image = var.web_image

      ports {
        container_port = 8080
      }

      # The run.app URL of the api, not the custom domain: it works before and regardless of
      # the DNS (infra/dominio), and it is the same service.
      env {
        name  = "BACKEND_URL"
        value = google_cloud_run_v2_service.api.uri
      }

      # Key of the `web` client (infra/DB.md, "Chave do site no Secret Manager"). Read at
      # request time by the BFF; it never goes to the browser.
      env {
        name = "BACKEND_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.api_key_web.secret_id
            version = "latest"
          }
        }
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        # CPU is only billed while a request is being served (an SSE answer counts as one
        # request for as long as it streams).
        cpu_idle          = true
        startup_cpu_boost = true
      }
    }
  }

  # A revision is rejected if the service account cannot read the secret, so the grant
  # comes first. The secret's version is added by hand (infra/DB.md), outside Terraform.
  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.web_api_key_web,
  ]
}

# Public: it is the site.
resource "google_cloud_run_v2_service_iam_member" "web_public" {
  project  = google_cloud_run_v2_service.web.project
  location = google_cloud_run_v2_service.web.location
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}
