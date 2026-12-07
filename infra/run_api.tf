# Cloud Run service "api": FastAPI + agent. The name is part of the contract with
# the deploy pipeline (api_service_name output), so do not rename it.
resource "google_cloud_run_v2_service" "api" {
  name     = "api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  # The service is stateless and rebuilt on every merge; the data lives on the database
  # VM's own disk (db.tf), which has its own protection. With the provider default
  # (true), any destroy or recreate of the service would be blocked for no benefit.
  deletion_protection = false

  template {
    service_account = google_service_account.backend.email

    scaling {
      min_instance_count = 0 # scale to zero: no idle cost
      max_instance_count = 2 # also caps the number of database connections
    }

    # Direct VPC egress: each instance gets an IP from the chatbot subnet and reaches
    # the database VM at its internal address (the host in the database-url secret).
    # No Serverless VPC Access connector, which would bill as always-on VMs.
    # PRIVATE_RANGES_ONLY: only traffic to private addresses enters the VPC. Vertex AI,
    # Secret Manager and the Querido Diario API stay on Cloud Run's normal internet
    # path, so no Cloud NAT (billed) is needed.
    vpc_access {
      egress = "PRIVATE_RANGES_ONLY"

      network_interfaces {
        network    = google_compute_network.chatbot.name
        subnetwork = google_compute_subnetwork.chatbot.name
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

      # Turns on the real providers (spec, section 8): the agent's LLM and the question
      # embeddings, through the Gemini Developer API with this API key. The free-trial billing
      # account cannot pay for Vertex AI, which is why the key is the path in use. The app
      # takes the key first when both variables are set. Without either variable it falls back
      # to the fake agent.
      env {
        name = "GEMINI_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.gemini_api_key.secret_id
            version = "latest"
          }
        }
      }

      # The Vertex AI path (roles/aiplatform.user, iam.tf, authenticated as the backend service
      # account, no key). Unused while GEMINI_API_KEY is set; it stays so that removing the key
      # falls back to Vertex once the billing account is paid.
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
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
  # account cannot read it, so those must be applied first. gemini-api-key has no version in
  # Terraform (its value is added by hand), so only the grant is awaited here.
  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.backend_database_url,
    google_secret_manager_secret_iam_member.backend_gemini_api_key,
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
