#!/bin/bash
# ExecStartPre of chatbot-postgres.service: everything the container needs before it
# starts. Safe to run on every boot and on every restart of the unit.
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/lib.sh"

# 1. Data disk. First boot ever: blank disk, gets formatted. Any later boot, including a
#    new VM that got the same disk attached: already has ext4, only mounted.
mount_data_disk

# 2. Password from Secret Manager into a root-only file on tmpfs. It never touches the
#    boot disk, instance metadata or the container environment (the image reads it
#    from POSTGRES_PASSWORD_FILE).
install -d -m 0700 "$(dirname "${PASSWORD_FILE}")"
retry 12 10 fetch_db_password

# 3. Image. With a registry host set, docker authenticates to Artifact Registry with
#    the VM service account (docker-credential-gcr is pre-installed on COS).
#    https://docs.cloud.google.com/container-optimized-os/docs/how-to/run-container-instance
if [ -n "${REGISTRY_HOST:-}" ]; then
  mkdir -p "${HOME}"
  docker-credential-gcr configure-docker --registries="${REGISTRY_HOST}" > /dev/null
fi
if ! retry 5 15 docker pull "${POSTGRES_IMAGE}"; then
  # A registry outage must not take down a database that already has its image.
  docker image inspect "${POSTGRES_IMAGE}" > /dev/null 2>&1 || { log "image ${POSTGRES_IMAGE} is not available"; exit 1; }
  log "pull failed, using the local copy of ${POSTGRES_IMAGE}"
fi
