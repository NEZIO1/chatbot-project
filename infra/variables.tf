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
