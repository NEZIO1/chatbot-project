# Offline checks of the database VM design. No cloud calls: the google provider is
# mocked, nothing is created. Run: terraform -chdir=infra test
mock_provider "google" {}

# Secrets adopted by an import block (secrets.tf). A mock provider cannot import, so the test
# overrides them; their values do not matter to the assertions below.
override_resource {
  target = google_secret_manager_secret.gemini_api_key
}

override_resource {
  target = google_secret_manager_secret.google_oauth_client_secret
}

variables {
  project_id                     = "test-project"
  region                         = "us-central1"
  github_planner_service_account = "github-planner@test-project.iam.gserviceaccount.com"
}

run "defaults_stay_inside_the_free_tier" {
  command = plan

  assert {
    condition     = google_compute_instance.db.machine_type == "e2-micro"
    error_message = "The database VM must be an e2-micro."
  }

  assert {
    condition     = google_compute_disk.db_data.type == "pd-standard" && google_compute_instance.db.boot_disk[0].initialize_params[0].type == "pd-standard"
    error_message = "Both disks must be pd-standard."
  }

  assert {
    condition     = google_compute_disk.db_data.size + google_compute_instance.db.boot_disk[0].initialize_params[0].size <= 30
    error_message = "Boot and data disks together must stay at 30 GB or less."
  }

  assert {
    condition     = google_compute_instance.db.scheduling[0].preemptible == false
    error_message = "The free tier covers non-preemptible VMs only."
  }

  assert {
    condition     = length(google_compute_instance.db.network_interface[0].access_config) == 0
    error_message = "By default the VM must have no external IP (billed)."
  }

  assert {
    condition     = length(google_artifact_registry_repository.dockerhub) == 1
    error_message = "Without an external IP the image comes from the Docker Hub remote repository."
  }

  assert {
    condition     = google_compute_address.db_internal.address == "10.10.0.10"
    error_message = "The internal address is part of the database-url contract."
  }
}

run "firewall_has_only_the_expected_holes" {
  command = plan

  assert {
    condition     = toset(google_compute_firewall.db_postgres_from_subnet.source_ranges) == toset(["10.10.0.0/24"]) && toset(one(google_compute_firewall.db_postgres_from_subnet.allow).ports) == toset(["5432"])
    error_message = "Postgres must be reachable only from the subnet."
  }

  assert {
    condition     = toset(google_compute_firewall.db_from_iap.source_ranges) == toset(["35.235.240.0/20"]) && toset(one(google_compute_firewall.db_from_iap.allow).ports) == toset(["22", "5432"])
    error_message = "SSH and Postgres must be reachable only from the IAP range."
  }
}

run "external_ip_is_opt_in" {
  command = plan

  variables {
    db_external_ip = true
  }

  assert {
    condition     = length(google_compute_instance.db.network_interface[0].access_config) == 1
    error_message = "db_external_ip = true must give the VM an external IP."
  }

  assert {
    condition     = length(google_artifact_registry_repository.dockerhub) == 0
    error_message = "With an external IP the image is pulled from Docker Hub, so the remote repository is not created."
  }
}

run "zone_outside_the_free_tier_is_rejected" {
  command = plan

  variables {
    region  = "europe-west1"
    db_zone = "europe-west1-b"
  }

  expect_failures = [var.db_zone]
}

run "zone_must_belong_to_the_region" {
  command = plan

  variables {
    db_zone = "us-east1-b"
  }

  expect_failures = [var.db_zone]
}

run "image_tag_must_be_pinned" {
  command = plan

  variables {
    postgres_image_tag = "pg16"
  }

  expect_failures = [var.postgres_image_tag]
}

# apply, so random_password has a value to look for. The google provider is still mocked.
run "password_never_reaches_instance_metadata" {
  command = apply

  assert {
    condition     = !strcontains(google_compute_instance.db.metadata["user-data"], random_password.db.result)
    error_message = "The database password must not be in the VM user-data."
  }

  assert {
    condition     = alltrue([for k, v in google_compute_instance.db.metadata : !strcontains(v, random_password.db.result)])
    error_message = "The database password must not be in any instance metadata value."
  }

  assert {
    condition     = strcontains(nonsensitive(google_secret_manager_secret_version.database_url.secret_data), "@10.10.0.10:5432/chatbot")
    error_message = "database-url must point at the reserved internal address."
  }

  assert {
    condition     = startswith(nonsensitive(google_secret_manager_secret_version.database_url.secret_data), "postgresql+psycopg://chatbot:")
    error_message = "database-url must use the SQLAlchemy psycopg 3 driver prefix."
  }
}
