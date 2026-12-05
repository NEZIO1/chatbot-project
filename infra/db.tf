# Postgres with pgvector on one free-tier Compute Engine VM, replacing Cloud SQL.
#
# Why: Cloud SQL db-f1-micro costs about US$ 9.40 a month even when idle (US$ 0.0105
# per hour plus US$ 0.17 per GB-month of SSD). Google's Free Tier covers one
# non-preemptible e2-micro VM per month in us-west1, us-central1 or us-east1 plus
# 30 GB-months of standard persistent disk
# (https://docs.cloud.google.com/free/docs/free-cloud-features).
#
# What we give up: Cloud SQL did backups, patching and networking for us. Here they are
# ours: backups are backups.tf plus infra/db/backup.sh, the OS is patched by recreating
# the VM, and the network is network.tf. Operations guide: infra/DB.md.
#
# FREE TIER RULES. Every one of these is billed if broken:
#   - machine type e2-micro, in a zone of us-west1, us-central1 or us-east1;
#   - standard persistent disk (pd-standard) only, 30 GB in total across ALL disks of
#     the project (boot 10 GB + data 20 GB = 30 GB). pd-balanced and pd-ssd are billed;
#   - no snapshots and no machine images (storage billed); backups go to Cloud Storage;
#   - non-preemptible, one VM at a time (a second e2-micro shares the same hours);
#   - no external IPv4 by default (var.db_external_ip). One address would also be free
#     (744 h per account per month in the Billing Catalog), but a database with no public
#     address is safer.
# The precondition on the instance fails the plan if the locals below are edited out
# of those rules.
locals {
  db_machine_type = "e2-micro"
  db_disk_type    = "pd-standard"
  db_boot_disk_gb = 10
  db_data_disk_gb = 20

  # The reserved internal address inside the subnet. The database-url secret points
  # here, so it must survive the VM being recreated.
  db_internal_ip = cidrhost(local.subnet_cidr, 10)

  db_name = "chatbot"
  db_user = "chatbot"

  db_password_secret_id = "db-password"
  db_backup_bucket_name = "${var.project_id}-db-backups"

  # Without an external IP the VM cannot reach Docker Hub, so the image comes from the
  # Artifact Registry remote repository (registry.tf), which caches Docker Hub.
  postgres_upstream_image = "pgvector/pgvector:${var.postgres_image_tag}"
  registry_host           = "${var.region}-docker.pkg.dev"
  postgres_image          = var.db_external_ip ? local.postgres_upstream_image : "${local.registry_host}/${var.project_id}/dockerhub/${local.postgres_upstream_image}"

  # Files copied to the VM by cloud-init. Plain files in infra/db/ so they can be read,
  # linted with shellcheck and tested without Terraform.
  db_files = {
    "/etc/chatbot-db/lib.sh"                        = file("${path.module}/db/lib.sh")
    "/etc/chatbot-db/prepare.sh"                    = file("${path.module}/db/prepare.sh")
    "/etc/chatbot-db/run-postgres.sh"               = file("${path.module}/db/run-postgres.sh")
    "/etc/chatbot-db/backup.sh"                     = file("${path.module}/db/backup.sh")
    "/etc/systemd/system/chatbot-postgres.service"  = file("${path.module}/db/chatbot-postgres.service")
    "/etc/systemd/system/chatbot-db-backup.service" = file("${path.module}/db/chatbot-db-backup.service")
    "/etc/systemd/system/chatbot-db-backup.timer"   = file("${path.module}/db/chatbot-db-backup.timer")
    "/etc/chatbot-db/config.env"                    = local.db_config_env
  }

  # Settings read by the scripts and by systemd (EnvironmentFile). Names and paths only:
  # the password is NOT here. Instance metadata is readable by the CI planner, which
  # only has roles/viewer, so a secret in user-data would leak to every pull request.
  db_config_env = <<-EOT
    POSTGRES_IMAGE=${local.postgres_image}
    REGISTRY_HOST=${var.db_external_ip ? "" : local.registry_host}
    POSTGRES_USER=${local.db_user}
    POSTGRES_DB=${local.db_name}
    PASSWORD_SECRET=projects/${var.project_id}/secrets/${local.db_password_secret_id}
    BACKUP_BUCKET=${local.db_backup_bucket_name}
    CONTAINER_NAME=chatbot-postgres
    PUBLISH=5432:5432
    DATA_DISK_DEVICE=/dev/disk/by-id/google-chatbot-pgdata
    DATA_DIR=/mnt/disks/pgdata
    PASSWORD_FILE=/run/chatbot-db/postgres_password
  EOT

  # cloud-init on Container-Optimized OS. Not the deprecated container startup agent
  # (konlet, the gce-container-declaration metadata key): Google's docs now say to use
  # cloud-init or a startup script with `docker run` instead
  # (https://docs.cloud.google.com/container-optimized-os/docs/how-to/create-configure-instance).
  # On COS, write_files and runcmd run on EVERY boot, and /etc is a tmpfs, so the files
  # are written again each time and `systemctl enable` would not stick. `start` it is.
  # --no-block: the first start pulls an image, and cloud-init must not wait for it.
  db_cloud_init = join("\n", [
    "#cloud-config",
    yamlencode({
      write_files = [
        for path, content in local.db_files : {
          path        = path
          owner       = "root"
          permissions = "0644"
          content     = content
        }
      ]
      runcmd = [
        "systemctl daemon-reload",
        "systemctl start --no-block chatbot-postgres.service",
        "systemctl start --no-block chatbot-db-backup.timer",
      ]
    }),
  ])
}

# The data lives here, apart from the VM: the VM can be destroyed and recreated (new
# OS image, new cloud-init) and gets this disk back with the data intact.
resource "google_compute_disk" "db_data" {
  name = "chatbot-db-data"
  zone = var.db_zone
  type = local.db_disk_type
  size = local.db_data_disk_gb

  # Losing this disk loses the database. Backups (backups.tf) are the second line of
  # defence, this is the first. To remove it on purpose, delete this block in a PR.
  lifecycle {
    prevent_destroy = true
  }

  depends_on = [google_project_service.apis]
}

resource "google_compute_address" "db_internal" {
  name         = "chatbot-db-internal"
  region       = var.region
  subnetwork   = google_compute_subnetwork.chatbot.self_link
  address_type = "INTERNAL"
  address      = local.db_internal_ip
  description  = "Fixed address of the database VM, used by the database-url secret."
}

# The VM is replaced (not updated in place) when the cloud-init changes, because
# cloud-init only runs at boot. Replacing is safe: the data is on the separate disk.
# The cost is a few minutes without a database, and a `migrate` job that runs during
# that window fails and has to be run again (infra/CI.md).
resource "terraform_data" "db_config" {
  triggers_replace = [sha256(local.db_cloud_init)]
}

resource "google_compute_instance" "db" {
  name         = "chatbot-db"
  zone         = var.db_zone
  machine_type = local.db_machine_type
  tags         = [local.db_network_tag]

  # Lets Terraform stop the VM for changes that need it (machine type, service account).
  allow_stopping_for_update = true

  boot_disk {
    initialize_params {
      # Container-Optimized OS: small, read-only root, Docker included, built for
      # containers. "stable" is the family Google patches most conservatively.
      image = "cos-cloud/cos-stable"
      size  = local.db_boot_disk_gb
      type  = local.db_disk_type
    }
  }

  attached_disk {
    source      = google_compute_disk.db_data.self_link
    device_name = "chatbot-pgdata" # shows up as /dev/disk/by-id/google-chatbot-pgdata
    mode        = "READ_WRITE"
  }

  network_interface {
    subnetwork = google_compute_subnetwork.chatbot.self_link
    network_ip = google_compute_address.db_internal.address

    # An empty access_config block is what gives the VM an ephemeral external IPv4.
    dynamic "access_config" {
      for_each = var.db_external_ip ? [1] : []
      content {}
    }
  }

  service_account {
    email = google_service_account.db.email
    # The scope is the broad one on purpose: what the VM can really do is decided by
    # IAM, and the service account only has the three grants in iam.tf and registry.tf.
    scopes = ["cloud-platform"]
  }

  # Not preemptible (the free tier excludes preemptible and Spot VMs). Live migration
  # keeps it running through host maintenance.
  scheduling {
    provisioning_model  = "STANDARD"
    preemptible         = false
    automatic_restart   = true
    on_host_maintenance = "MIGRATE"
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  metadata = {
    user-data = local.db_cloud_init
    # IAM decides who can SSH (roles/compute.osAdminLogin plus IAP), instead of SSH
    # keys pasted into metadata.
    enable-oslogin         = "TRUE"
    block-project-ssh-keys = "TRUE"
  }

  lifecycle {
    # A newer cos-stable image must not recreate the VM behind our back. The OS is
    # updated on purpose (infra/DB.md), by replacing the VM.
    ignore_changes       = [boot_disk[0].initialize_params[0].image]
    replace_triggered_by = [terraform_data.db_config]

    precondition {
      condition = (
        local.db_machine_type == "e2-micro" &&
        local.db_disk_type == "pd-standard" &&
        local.db_boot_disk_gb + local.db_data_disk_gb <= 30
      )
      error_message = "Free Tier broken: the database VM must be an e2-micro with pd-standard disks totalling at most 30 GB. Anything else is billed. See the FREE TIER RULES at the top of infra/db.tf."
    }
  }

  # The VM reads its secret, writes backups and pulls its image as soon as it boots, so
  # those grants and the secret value must exist before it does.
  depends_on = [
    google_secret_manager_secret_version.db_password,
    google_secret_manager_secret_iam_member.db_db_password,
    google_storage_bucket_iam_member.db_backups_creator,
    google_artifact_registry_repository_iam_member.db_dockerhub_reader,
    google_compute_firewall.db_postgres_from_subnet,
    google_compute_firewall.db_from_iap,
  ]
}
