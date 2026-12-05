locals {
  # APIs the bootstrap itself needs. Cloud Billing is used to link the project to the
  # billing account, and IAM, IAM Credentials and Security Token Service back the
  # GitHub Actions authentication. The base layer (infra/) enables the rest.
  bootstrap_apis = toset([
    "cloudresourcemanager.googleapis.com",
    "serviceusage.googleapis.com",
    "cloudbilling.googleapis.com",
    "billingbudgets.googleapis.com",
    "storage.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
  ])

  # Alert thresholds as a fraction of the monthly budget.
  budget_thresholds = [0.5, 0.9, 1.0]
}

# Personal Google account, so there is no org_id or folder_id.
# auto_create_network keeps its default: setting it to false makes the provider enable the
# Compute Engine API just to delete the default network, and that API is outside the allowed
# list. This bootstrap never enables Compute, and GCP creates the default network only when
# that API is first enabled in a project. infra/ does enable it now (the database VM), so the
# default network appears at that first apply, with its permissive default-allow-ssh and
# default-allow-rdp rules. Nothing runs on it (the VM uses the "chatbot" VPC), so it is
# harmless, and it can be deleted by hand if wanted (see infra/DB.md).
# deletion_policy PREVENT makes `terraform destroy` refuse to delete the project.
resource "google_project" "main" {
  name            = var.project_id
  project_id      = var.project_id
  billing_account = var.billing_account_id
  deletion_policy = "PREVENT"
}

resource "google_project_service" "bootstrap" {
  for_each = local.bootstrap_apis

  project = google_project.main.project_id
  service = each.value

  # Leave APIs on if this resource is ever removed: other layers may depend on them.
  disable_on_destroy = false
}

# Remote state for the base layer (and, after migration, for this layer too).
# The state holds the generated database password, so the bucket is private and versioned.
resource "google_storage_bucket" "tfstate" {
  project  = google_project.main.project_id
  name     = "${var.project_id}-tfstate"
  location = var.region

  versioning {
    enabled = true
  }

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  # Losing this bucket loses the record of every resource, so block accidental destroys.
  force_destroy = false

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.bootstrap]
}

# Monthly budget alert limited to this project.
# Credits are excluded so alerts follow gross spend: with limited credit, what matters is
# how much of it is being consumed, not the net amount billed after credits.
# With no notification channels set, GCP emails the billing account admins and users.
resource "google_billing_budget" "monthly" {
  provider = google.billing

  billing_account = var.billing_account_id
  display_name    = "${var.project_id}-monthly"

  budget_filter {
    projects               = ["projects/${google_project.main.number}"]
    calendar_period        = "MONTH"
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
  }

  amount {
    specified_amount {
      currency_code = "BRL"
      units         = tostring(var.budget_amount_brl)
    }
  }

  dynamic "threshold_rules" {
    for_each = local.budget_thresholds

    content {
      threshold_percent = threshold_rules.value
      spend_basis       = "CURRENT_SPEND"
    }
  }

  depends_on = [google_project_service.bootstrap]
}
