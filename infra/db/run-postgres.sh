#!/bin/bash
# ExecStart of chatbot-postgres.service. exec makes docker the main process of the
# unit, so systemd sees the container's life as the service's life.
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/lib.sh"

# Sizing for an e2-micro (1 GB of RAM shared with COS, Docker and the guest agent):
#
# --memory 700m, no swap: a hard cap keeps a runaway query from starving sshd and the
#   guest agent. If Postgres hits it, only Postgres is killed and systemd restarts it.
# --shm-size 128m: Docker's default /dev/shm is 64 MB, too small for parallel queries.
# shared_buffers 128MB: about a fifth of the cap, the usual starting point for a small
#   server. The rest is left to the OS page cache.
# effective_cache_size 384MB: a planner hint (no memory is reserved), set to what the
#   cache can realistically hold under the cap.
# work_mem 4MB: per sort or hash node, per connection. Small on purpose, so 50
#   connections running a few nodes each cannot add up to more than the cap.
# maintenance_work_mem 64MB: index builds and VACUUM. The HNSW index of pgvector
#   builds slower when its graph does not fit in it, but still finishes.
# max_connections 50: the application needs far fewer. Each process holds a pool of at
#   most 3 + 2 overflow connections (backend/app/config.py), and there are at most 4
#   processes at a time (2 api instances at most, plus the migrate and ingest jobs),
#   so 4 x 5 = 20. Postgres keeps 3 for superusers, and the rest is room for the
#   backup, an admin psql through the IAP tunnel and a rolling deploy where old and new
#   revisions overlap. More would only cost memory: every backend is a process.
exec docker run --rm --name "${CONTAINER_NAME}" \
  --memory=700m --memory-swap=700m --shm-size=128m \
  -p "${PUBLISH}" \
  -e POSTGRES_USER="${POSTGRES_USER}" \
  -e POSTGRES_DB="${POSTGRES_DB}" \
  -e POSTGRES_PASSWORD_FILE=/run/secrets/postgres_password \
  -e PGDATA=/var/lib/postgresql/data/pgdata \
  -v "${DATA_DIR}:/var/lib/postgresql/data" \
  -v "${PASSWORD_FILE}:/run/secrets/postgres_password:ro" \
  "${POSTGRES_IMAGE}" \
  postgres \
  -c shared_buffers=128MB \
  -c effective_cache_size=384MB \
  -c work_mem=4MB \
  -c maintenance_work_mem=64MB \
  -c max_connections=50
