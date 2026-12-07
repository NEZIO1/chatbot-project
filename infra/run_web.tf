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

      # Site login (spec, section 4, "Acesso ao site"): Auth.js with Google, and the allowlist the
      # site checks at sign-in and on every request.
      env {
        name = "AUTH_SECRET"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.auth_secret.secret_id
            version = "latest"
          }
        }
      }

      env {
        name = "AUTH_GOOGLE_SECRET"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.google_oauth_client_secret.secret_id
            version = "latest"
          }
        }
      }

      env {
        name  = "AUTH_GOOGLE_ID"
        value = var.google_oauth_client_id
      }

      env {
        name  = "ALLOWED_EMAILS"
        value = var.web_allowed_emails
      }

      # The public origin. Behind Cloud Run the standalone Next server binds to 0.0.0.0, so the
      # request URL Auth.js sees is http://0.0.0.0:8080. Without AUTH_URL it sent that as the OAuth
      # redirect_uri, and Google refused the token exchange ("doesn't comply with Google's OAuth 2.0
      # policy"). A visitor on the run.app URL finishes the login on this origin.
      env {
        name  = "AUTH_URL"
        value = var.web_public_url
      }

      # The site answers on two hosts (the custom domain and the run.app URL), and Auth.js builds
      # the OAuth callback URL from the request's host. Without this it refuses both ("UntrustedHost").
      env {
        name  = "AUTH_TRUST_HOST"
        value = "true"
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
  # comes first. The versions of api-key-web and google-oauth-client-secret are added by hand,
  # outside Terraform; the one of auth-secret is generated here.
  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.web_api_key_web,
    google_secret_manager_secret_iam_member.web_auth_secret,
    google_secret_manager_secret_iam_member.web_google_oauth_client_secret,
    google_secret_manager_secret_version.auth_secret,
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
