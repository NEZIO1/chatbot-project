# Remote state for the bootstrap layer. Partial on purpose: the bucket name is passed with
# -backend-config at init time, so no real value lives in git. See README.md, step 2.
terraform {
  backend "gcs" {
    prefix = "bootstrap"
  }
}
