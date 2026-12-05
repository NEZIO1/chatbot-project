# GitHub Actions authentication through Workload Identity Federation.
# CI never holds a long-lived key: GitHub issues a short-lived OIDC token per job, and
# Google exchanges it for credentials of one of the two service accounts below.
# Two identities on purpose: pull requests can only plan (read), and only the master
# branch can apply (write). The split is enforced by the principalSet bindings.

locals {
  # Branch allowed to impersonate the deployer. Pair it with branch protection on GitHub.
  deploy_ref = "refs/heads/master"

  # Roles the deployer needs to run `terraform apply` on the base layer (infra/).
  #
  # The database VM (infra/db.tf, network.tf, backups.tf) needs four roles. Compute
  # Engine splits its permissions on purpose, so no single narrow role covers it:
  #   compute.instanceAdmin.v1  the VM and its disks (create, attach, delete, metadata).
  #                             Its docs: full control of instances, disks and images,
  #                             read-only on networking.
  #   compute.networkAdmin      the VPC, the subnet and the reserved internal address.
  #                             Read-only on firewall rules by design.
  #   compute.securityAdmin     the firewall rules, which networkAdmin cannot write.
  #   storage.admin             creating the backup bucket (storage.buckets.create is only
  #                             in this predefined role) and setting its IAM. It is
  #                             project-wide, which is wider than needed, but the deployer
  #                             already holds projectIamAdmin and can grant itself any
  #                             role, so a narrower role would not change what a hijacked
  #                             master branch can do (see "Proteção da master" in the README).
  # Not used because they are broader: compute.admin (adds images, snapshots, licenses)
  # and compute.networkUser (not needed by the deployer, Cloud Run's service agent has it).
  # https://docs.cloud.google.com/compute/docs/access/iam
  deployer_project_roles = toset([
    "roles/run.admin",
    "roles/compute.instanceAdmin.v1",
    "roles/compute.networkAdmin",
    "roles/compute.securityAdmin",
    "roles/storage.admin",
    "roles/secretmanager.admin",
    "roles/artifactregistry.admin",
    "roles/cloudscheduler.admin",
    "roles/iam.serviceAccountAdmin",
    "roles/iam.serviceAccountUser",
    "roles/resourcemanager.projectIamAdmin",
    "roles/serviceusage.serviceUsageAdmin",
  ])
}

resource "google_iam_workload_identity_pool" "github" {
  project                   = google_project.main.project_id
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  description               = "Identities issued by GitHub Actions OIDC tokens."

  depends_on = [google_project_service.bootstrap]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  project                            = google_project.main.project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub"

  # Tokens from any other repository are rejected before they reach an IAM binding.
  # The numeric id is checked too: a deleted repo name could be recreated by someone else.
  attribute_condition = "assertion.repository == '${var.github_repository}' && assertion.repository_id == '${var.github_repository_id}'"

  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
    "attribute.event_name" = "assertion.event_name"
    # One attribute for repository plus ref, so a single binding can say "this repo, this branch".
    "attribute.repo_ref" = "assertion.repository + '@' + assertion.ref"
  }

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# Planner: runs on pull requests (any ref). Read-only.
resource "google_service_account" "planner" {
  project      = google_project.main.project_id
  account_id   = "github-planner"
  display_name = "GitHub Actions planner (read-only)"

  depends_on = [google_project_service.bootstrap]
}

resource "google_project_iam_member" "planner_viewer" {
  project = google_project.main.project_id
  role    = "roles/viewer"
  member  = "serviceAccount:${google_service_account.planner.email}"
}

# roles/viewer cannot read bucket IAM policies (storage.buckets.getIamPolicy), and the
# plan refreshes google_storage_bucket_iam_member resources (the db backup bucket).
# Security Reviewer adds read access to IAM policies only; it changes nothing.
resource "google_project_iam_member" "planner_security_reviewer" {
  project = google_project.main.project_id
  role    = "roles/iam.securityReviewer"
  member  = "serviceAccount:${google_service_account.planner.email}"
}

# Reading state is needed to plan. The state holds secret values (database password),
# so the planner can read them. Acceptable for a single-team repository.
resource "google_storage_bucket_iam_member" "planner_state_reader" {
  bucket = google_storage_bucket.tfstate.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.planner.email}"
}

resource "google_service_account_iam_member" "planner_impersonation" {
  service_account_id = google_service_account.planner.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}

# Deployer: runs terraform apply. Reachable only from the master branch.
resource "google_service_account" "deployer" {
  project      = google_project.main.project_id
  account_id   = "github-deployer"
  display_name = "GitHub Actions deployer (apply, master only)"

  depends_on = [google_project_service.bootstrap]
}

resource "google_project_iam_member" "deployer" {
  for_each = local.deployer_project_roles

  project = google_project.main.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.deployer.email}"
}

resource "google_storage_bucket_iam_member" "deployer_state_admin" {
  bucket = google_storage_bucket.tfstate.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.deployer.email}"
}

resource "google_service_account_iam_member" "deployer_impersonation" {
  service_account_id = google_service_account.deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repo_ref/${var.github_repository}@${local.deploy_ref}"
}
