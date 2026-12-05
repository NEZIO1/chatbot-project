# Only the APIs this layer needs. Cloud Resource Manager, Service Usage,
# Cloud Billing Budget and Cloud Storage are enabled by infra/bootstrap.
locals {
  apis = toset([
    "run.googleapis.com",
    # VPC, firewall, the database VM and its disks.
    "compute.googleapis.com",
    # Identity-Aware Proxy: SSH and psql tunnels into the private database VM
    # (infra/DB.md). Free of charge. The IAP docs do not list it as a prerequisite
    # for TCP forwarding, so this is cheap insurance, not a known requirement.
    "iap.googleapis.com",
    "secretmanager.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudscheduler.googleapis.com",
    "aiplatform.googleapis.com",
    "iam.googleapis.com",
  ])
}

resource "google_project_service" "apis" {
  for_each = local.apis

  service = each.value

  # A destroy of this layer must not switch APIs off: other resources (and the
  # bootstrap layer) may still rely on them.
  disable_on_destroy = false
}
