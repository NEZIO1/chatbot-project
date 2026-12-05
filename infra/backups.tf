# Daily pg_dump files of the database, uploaded by the VM (infra/db/backup.sh).
# Cloud SQL did this for us; on a plain VM it is our job. Restore steps: infra/DB.md.
#
# Cost: Cloud Storage Free Tier covers 5 GB-months of Standard storage in us-central1,
# us-east1 and us-west1 (https://docs.cloud.google.com/free/docs/free-cloud-features).
# With 14 days of retention, the free tier holds while one dump stays under about 350 MB.
# Above that, storage is billed (about US$ 0.02 per GB-month in us-central1).
resource "google_storage_bucket" "db_backups" {
  name          = local.db_backup_bucket_name
  location      = var.region
  storage_class = "STANDARD"

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  # Refuses to delete a bucket that still holds backups.
  force_destroy = false

  # Soft delete is on by default (7 days) and billed at the storage rate: deleted
  # dumps would keep costing money for a week after the lifecycle rule removed them.
  soft_delete_policy {
    retention_duration_seconds = 0
  }

  lifecycle_rule {
    condition {
      age = 14
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}
