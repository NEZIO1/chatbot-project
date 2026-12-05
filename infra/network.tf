# Private network of the project. Its only purpose is to keep the database off the
# internet: Cloud Run reaches Postgres through this VPC (Direct VPC egress), and the
# owner reaches it through an IAP tunnel. Nothing here costs money: VPC, subnets and
# firewall rules are free, and Direct VPC egress has no connector to pay for (the
# Serverless VPC Access connector does bill, as Compute Engine VMs).
locals {
  # One /24 for everything. Cloud Run Direct VPC egress takes one IP per running
  # instance from it (its docs ask for /26 or larger), and the database VM gets a fixed
  # address inside it. 254 addresses are far above the 2 api instances + 2 jobs.
  subnet_cidr = "10.10.0.0/24"

  # Source range of Identity-Aware Proxy TCP forwarding. IAP is the only way in from
  # outside: it checks IAM (roles/iap.tunnelResourceAccessor) before it opens a tunnel.
  # https://docs.cloud.google.com/iap/docs/using-tcp-forwarding
  iap_range = "35.235.240.0/20"

  # Firewall rules target the database VM by this tag, so a future VM in the same
  # network does not inherit them.
  db_network_tag = "chatbot-db"
}

# Custom mode: no automatic subnets in every region, only the one below.
resource "google_compute_network" "chatbot" {
  name                    = "chatbot"
  auto_create_subnetworks = false

  depends_on = [google_project_service.apis]
}

resource "google_compute_subnetwork" "chatbot" {
  name          = "chatbot"
  region        = var.region
  network       = google_compute_network.chatbot.self_link
  ip_cidr_range = local.subnet_cidr

  # Lets the VM, which has no external IP by default, reach Google APIs (Secret Manager,
  # Cloud Storage, Artifact Registry) without Cloud NAT. NAT is billed, this is not.
  private_ip_google_access = true
}

# Ingress is denied by default (implied rule). These are the only two holes.
#
# 1. Postgres only from the subnet: Cloud Run Direct VPC egress instances get their
#    IP from it. Cloud Run's other egress (Vertex AI, Querido Diario) is not routed
#    through the VPC (see egress = PRIVATE_RANGES_ONLY in run_api.tf).
resource "google_compute_firewall" "db_postgres_from_subnet" {
  name        = "chatbot-allow-postgres-from-subnet"
  network     = google_compute_network.chatbot.name
  description = "Postgres only from the chatbot subnet (Cloud Run Direct VPC egress)."
  direction   = "INGRESS"

  allow {
    protocol = "tcp"
    ports    = ["5432"]
  }

  source_ranges = [local.subnet_cidr]
  target_tags   = [local.db_network_tag]
}

# 2. SSH and Postgres only from the IAP range, for the owner: `gcloud compute ssh
#    --tunnel-through-iap` and `gcloud compute start-iap-tunnel` (infra/DB.md). Admin
#    tasks such as creating API keys run on the owner's laptop through the tunnel, so
#    the generated key is printed on a local terminal and never reaches Cloud Logging
#    (a Cloud Run job would log it). The range is not "the internet": IAP only forwards
#    for principals that pass the IAM check.
resource "google_compute_firewall" "db_from_iap" {
  name        = "chatbot-allow-iap-to-db"
  network     = google_compute_network.chatbot.name
  description = "SSH (22) and Postgres (5432) through Identity-Aware Proxy tunnels only."
  direction   = "INGRESS"

  allow {
    protocol = "tcp"
    ports    = ["22", "5432"]
  }

  source_ranges = [local.iap_range]
  target_tags   = [local.db_network_tag]
}
