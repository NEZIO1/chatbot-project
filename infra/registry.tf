resource "google_artifact_registry_repository" "chatbot" {
  repository_id = "chatbot"
  location      = var.region
  format        = "DOCKER"
  description   = "Docker images for the api and web Cloud Run services."

  # CI pushes one image per merge, so versions pile up and storage is billed.
  # When a version matches both a KEEP and a DELETE policy, KEEP wins.
  cleanup_policy_dry_run = false

  cleanup_policies {
    id     = "keep-recent-versions"
    action = "KEEP"

    # Applies per package (api, web): the 10 newest versions of each stay.
    most_recent_versions {
      keep_count = 10
    }
  }

  cleanup_policies {
    id     = "delete-old-untagged"
    action = "DELETE"

    # Untagged images are leftovers of a tag that moved to a newer digest.
    condition {
      tag_state  = "UNTAGGED"
      older_than = "604800s" # 7 days
    }
  }

  cleanup_policies {
    id     = "delete-everything-else"
    action = "DELETE"

    # Only the 10 newest versions per image survive; rollback beyond 10 merges is not a requirement.
    condition {
      tag_state = "ANY"
    }
  }

  depends_on = [google_project_service.apis]
}

# Pull-through cache of Docker Hub, used only by the database VM to get the
# pgvector/pgvector image. The VM has no external IP (var.db_external_ip = false), so it
# cannot reach Docker Hub, but it can reach Artifact Registry through Private Google
# Access. The first pull makes Artifact Registry fetch the image from Docker Hub and
# keep a copy (about 154 MB, billed at US$ 0.10 per GB-month above the 0.5 GB free tier
# of the whole account, https://cloud.google.com/artifact-registry/pricing).
# Image path on the VM: <region>-docker.pkg.dev/<project>/dockerhub/pgvector/pgvector:<tag>
# https://docs.cloud.google.com/artifact-registry/docs/repositories/remote-repo
resource "google_artifact_registry_repository" "dockerhub" {
  count = var.db_external_ip ? 0 : 1

  repository_id = "dockerhub"
  location      = var.region
  format        = "DOCKER"
  mode          = "REMOTE_REPOSITORY"
  description   = "Docker Hub pull-through cache for the database VM."

  remote_repository_config {
    description = "Docker Hub, unauthenticated"

    docker_repository {
      public_repository = "DOCKER_HUB"
    }
  }

  depends_on = [google_project_service.apis]
}

# Pull access on this repository only, never on the project.
resource "google_artifact_registry_repository_iam_member" "db_dockerhub_reader" {
  count = var.db_external_ip ? 0 : 1

  project    = google_artifact_registry_repository.dockerhub[0].project
  location   = google_artifact_registry_repository.dockerhub[0].location
  repository = google_artifact_registry_repository.dockerhub[0].name
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:${google_service_account.db.email}"
}
