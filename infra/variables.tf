variable "project_id" {
  description = "GCP project id created by infra/bootstrap."
  type        = string
}

variable "region" {
  description = "Region for Artifact Registry, Cloud SQL and (later) Cloud Run. Must offer the Vertex AI model chosen in the spec, section 8."
  type        = string
}

variable "sql_tier" {
  description = "Cloud SQL machine tier. The smallest shared-core tier is enough for the MVP."
  type        = string
  default     = "db-f1-micro"
}

variable "github_planner_service_account" {
  description = "Email of the github-planner service account (bootstrap output planner_service_account). It needs to read the database-url secret version during terraform plan."
  type        = string
}

variable "api_image" {
  description = "Container image of the api service and of the migrate and ingest jobs. The default is Google's public hello image, so the first apply works before any image of ours exists; the deploy pipeline overrides it with <registry_url>/api:<git sha>."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "web_image" {
  description = "Container image of the web service (task I4). Declared now so the pipeline can already pass it; same hello default as api_image, overridden with <registry_url>/web:<git sha>."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}
