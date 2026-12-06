# Cloud Run jobs. They run the same image as the api service and only change the
# command. The job names are part of the contract with the deploy pipeline
# (migrate_job_name and ingest_job_name outputs), so do not rename them.
locals {
  jobs = {
    # Run by the pipeline after every apply (see infra/CI.md, migration rule).
    # No retry: a failing migration is deterministic, and running it again only
    # delays the red workflow.
    migrate = {
      command     = ["alembic"]
      args        = ["upgrade", "head"]
      timeout     = "600s"
      max_retries = 0
      memory      = "512Mi"
    }

    # Triggered daily by Cloud Scheduler (scheduler.tf). One retry is safe because
    # the ingestion is idempotent (a diary is identified by the hash of its file).
    # More memory than the api: whole diary texts are cleaned and chunked in memory.
    ingest = {
      command     = ["chatbot"]
      args        = ["ingest", "run"]
      timeout     = "3600s"
      max_retries = 1
      memory      = "1Gi"
    }
  }
}

resource "google_cloud_run_v2_job" "jobs" {
  for_each = local.jobs

  name     = each.key
  location = var.region

  # Same reasoning as the api service: stateless, recreated by the pipeline.
  deletion_protection = false

  template {
    # One task per execution: neither job is split into parallel shards.
    task_count  = 1
    parallelism = 1

    template {
      service_account = google_service_account.backend.email
      timeout         = each.value.timeout
      max_retries     = each.value.max_retries

      # Same Direct VPC egress as the api service (see run_api.tf). A job needs it too:
      # migrate and ingest talk to the private database. Jobs support Direct VPC
      # egress only, and a job that runs for more than an hour can see its connections
      # broken by a maintenance event (ingest has a 3600 s timeout, so it stays under).
      # https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc
      vpc_access {
        egress = "PRIVATE_RANGES_ONLY"

        network_interfaces {
          network    = google_compute_network.chatbot.name
          subnetwork = google_compute_subnetwork.chatbot.name
        }
      }

      containers {
        image   = var.api_image
        command = each.value.command
        args    = each.value.args

        env {
          name = "DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.database_url.secret_id
              version = "latest"
            }
          }
        }

        # Same as the api service (run_api.tf). `ingest` needs it to embed and to extract
        # licitacoes; without it the job refuses to run, on purpose (it would store fake
        # embeddings). `migrate` does not use it, but the two jobs share one template.
        env {
          name  = "GCP_PROJECT_ID"
          value = var.project_id
        }

        resources {
          limits = {
            cpu    = "1"
            memory = each.value.memory
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_secret_manager_secret_iam_member.backend_database_url,
    google_secret_manager_secret_version.database_url,
  ]
}
