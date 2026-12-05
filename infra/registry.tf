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
