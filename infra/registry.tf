resource "google_artifact_registry_repository" "chatbot" {
  repository_id = "chatbot"
  location      = var.region
  format        = "DOCKER"
  description   = "Docker images for the api and web Cloud Run services."

  depends_on = [google_project_service.apis]
}
