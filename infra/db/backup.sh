#!/bin/bash
# Daily backup: pg_dump in custom format, checked, then uploaded to the backup bucket
# with the VM service account (objectCreator only). Started by chatbot-db-backup.timer;
# run it by hand with: sudo systemctl start chatbot-db-backup.service
set -euo pipefail
# shellcheck disable=SC1091
. "$(dirname "$0")/lib.sh"

object="chatbot-$(date -u +%Y%m%dT%H%M%SZ).dump"
# /var/tmp is on the stateful disk of COS (disk-backed, unlike /tmp).
workdir="$(mktemp -d /var/tmp/chatbot-backup.XXXXXX)"
trap 'rm -rf "${workdir}"' EXIT
file="${workdir}/${object}"

# pg_dump runs inside the container, over the local socket, so no password is needed
# and none ends up in a command line. --format=custom is compressed and lets
# pg_restore pick what to restore.
log "dumping ${POSTGRES_DB}"
docker exec "${CONTAINER_NAME}" pg_dump \
  --username="${POSTGRES_USER}" --dbname="${POSTGRES_DB}" --format=custom > "${file}"

# A dump that pg_restore cannot read is worse than no dump: it looks like a backup.
docker exec -i "${CONTAINER_NAME}" pg_restore --list < "${file}" > /dev/null

# Simple (single request) upload. Fine for a database of this size; switch to a
# resumable upload if a dump ever passes a few GB.
# -T streams the file instead of loading it in memory (the VM has 1 GB).
log "uploading ${object} ($(wc -c < "${file}") bytes)"
token="$(access_token)"
auth_curl "${token}" -X POST -T "${file}" -H 'Content-Type: application/octet-stream' \
  "${STORAGE_URL}/upload/storage/v1/b/${BACKUP_BUCKET}/o?uploadType=media&name=${object}" \
  -o /dev/null
log "done: gs://${BACKUP_BUCKET}/${object}"
