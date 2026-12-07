variable "project_id" {
  description = "GCP project id created by infra/bootstrap."
  type        = string
}

variable "region" {
  description = "Region for Artifact Registry, the VPC, the database VM, Cloud Run and the backup bucket. Must offer the Vertex AI model chosen in the spec, section 8, and must be a Free Tier region for Compute Engine and Cloud Storage (us-west1, us-central1 or us-east1)."
  type        = string
}

variable "db_zone" {
  description = "Zone of the database VM and of its data disk. Must be inside var.region and inside a Free Tier region: the e2-micro VM and 30 GB of standard disk are free only in us-west1, us-central1 and us-east1 (https://docs.cloud.google.com/free/docs/free-cloud-features). Changing it later means a new data disk, which is blocked by prevent_destroy on purpose."
  type        = string
  default     = "us-central1-a"

  validation {
    condition     = can(regex("^(us-west1|us-central1|us-east1)-[a-z]$", var.db_zone))
    error_message = "db_zone must be a zone of us-west1, us-central1 or us-east1. Outside them the e2-micro VM and the standard disk are billed (Free Tier, https://docs.cloud.google.com/free/docs/free-cloud-features)."
  }

  validation {
    condition     = startswith(var.db_zone, "${var.region}-")
    error_message = "db_zone must be a zone of var.region."
  }
}

variable "postgres_image_tag" {
  description = "Tag of the pgvector/pgvector image that runs the database. Pinned on purpose: the VM is replaced when it changes, so a bump is always a reviewed PR. Pick tags like <pgvector version>-pg16-bookworm on https://hub.docker.com/r/pgvector/pgvector/tags and stay on Postgres 16 (a major bump needs pg_upgrade or a dump and restore, see infra/DB.md)."
  type        = string
  default     = "0.8.7-pg16-bookworm"

  validation {
    condition     = can(regex("^[0-9]+\\.[0-9]+\\.[0-9]+-pg16-[a-z]+$", var.postgres_image_tag))
    error_message = "postgres_image_tag must look like 0.8.7-pg16-bookworm (exact pgvector version, Postgres 16, Debian release)."
  }
}

variable "db_external_ip" {
  description = "Give the database VM an ephemeral external IPv4 address. Default false: the VM has no public address at all, reaches Google APIs through Private Google Access and pulls the Postgres image from an Artifact Registry remote repository. Cost is not the reason: the Cloud Billing Catalog SKU \"External IP Charge on a Standard VM\" bills US$ 0 for the first 744 hours per billing account per month, then US$ 0.005 per hour, so one address is free. The reason is security: a database with no public address has nothing to attack from the internet. Set true only as a fallback if pulling through the remote repository fails."
  type        = bool
  default     = false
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

# Site login (spec, section 4, "Acesso ao site"). Both come from repository variables, passed by
# the pipeline as TF_VAR_, so the emails never land in the repository. Empty is valid: the apply
# works and the site lets nobody in (fail closed).
variable "web_allowed_emails" {
  description = "Comma-separated emails allowed to sign in to the site (ALLOWED_EMAILS). Empty means nobody."
  type        = string
  default     = ""
}

variable "google_oauth_client_id" {
  description = "Client ID of the Google OAuth client used by the site login (AUTH_GOOGLE_ID). Not a secret: it is sent to the browser in the OAuth redirect."
  type        = string
  default     = ""
}

variable "web_public_url" {
  description = "Public origin of the site (AUTH_URL). Auth.js builds its OAuth callback and redirects from it."
  type        = string
  default     = "https://chatbot.hml.vhmac.com"
}
