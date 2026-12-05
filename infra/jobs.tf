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

      volumes {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [google_sql_database_instance.main.connection_name]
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

        volume_mounts {
          name       = "cloudsql"
          mount_path = "/cloudsql"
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
    google_project_iam_member.backend_cloudsql_client,
    google_secret_manager_secret_iam_member.backend_database_url,
    google_secret_manager_secret_version.database_url,
  ]
}
